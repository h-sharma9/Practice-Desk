"""A polling supervisor with short-lived, independently killable attempts."""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

from .store import DATA, db, init, uid

LIMIT = 3
TIMEOUT = 180
MAX_ACTIVE = int(os.getenv("DESK_JOBS", "2"))
if MAX_ACTIVE not in (1, 2):
    raise ValueError("DESK_JOBS must be 1 or 2")


def fail(job, message, permanent=False):
    stop = permanent or job["attempts"] >= LIMIT
    with db(True) as c:
        c.execute(
            """UPDATE jobs SET state=?,error=?,lease=NULL,due=? WHERE id=? AND lease=? AND state='Processing'""",
            (
                "Failed" if stop else "Queued",
                message,
                time.time() + 2 ** job["attempts"],
                job["id"],
                job["lease"],
            ),
        )


def claim():
    now = time.time()
    with db(True) as c:
        c.execute(
            """UPDATE jobs SET state=CASE WHEN attempts>=? THEN 'Failed' ELSE 'Queued' END,
            error='Worker interrupted. Retry if needed.',lease=NULL,due=? WHERE state='Processing' AND due<=?""",
            (LIMIT, now, now),
        )
        if c.execute("SELECT count(*) FROM jobs WHERE state='Processing'").fetchone()[0] >= MAX_ACTIVE:
            return
        row = c.execute(
            """SELECT j.id FROM jobs j JOIN firms f ON f.id=j.firm
            WHERE j.state='Queued' AND j.due<=?
            AND NOT EXISTS(SELECT 1 FROM jobs k WHERE k.state='Processing' AND k.firm=j.firm)
            ORDER BY f.last_run, j.due, j.created LIMIT 1""",
            (now,),
        ).fetchone()
        if not row:
            return
        job = dict(
            c.execute(
                """UPDATE jobs SET state='Processing',stage='extraction',attempts=attempts+1,
            lease=?,due=?,error=NULL WHERE id=? RETURNING *""",
                (uid(), now + TIMEOUT + 5, row[0]),
            ).fetchone()
        )
        c.execute("UPDATE firms SET last_run=? WHERE id=?", (now, job["firm"]))
        return job


def passages(job, result):
    headers = {(t["source"]["page"], t["source"]["line"]): t["headers"] for t in result["tables"]}
    for page in result["pages"]:
        lines = page["lines"]
        heading = lines[0]["text"][:160] if lines else ""
        sub = ""
        columns = None
        for i, line in enumerate(lines):
            text = line["text"]
            if re.match(r"^\d+\.\s", text):
                heading = text
            if columns and len(columns) != len(line["cells"]):
                columns = None
                sub = ""
            if (page["number"], i + 1) in headers:
                columns = headers[page["number"], i + 1]
                sub = text
            if re.match(r"^\d+\.\d+\s", text):
                sub = text
            context = " · ".join(l["text"][:240] for l in lines[max(0, i - 1) : i + 2] if l != line)
            yield (
                job["firm"],
                job["client"],
                job["id"],
                text,
                heading + (" / " + sub if sub else ""),
                context,
                json.dumps(line["source"]),
            )


def publish(job, result):
    # Only this attempt may link its page files. FTS writes, facts, version and state commit together.
    facts = {k: result[k] for k in ("kind", "fields")}
    # Small explicit document references let the search layer distinguish unrelated contracts.
    facts["refs"] = sorted(
        set(re.findall(r"\b[A-Z]{2,}[-/]\d[\w-]*", result["pages"][0]["transcription"][:250]))
    )
    blob = json.dumps(result, ensure_ascii=False)
    with db(True) as c:
        ok = c.execute(
            "SELECT 1 FROM jobs WHERE id=? AND lease=? AND state='Processing' AND due>?",
            (job["id"], job["lease"], time.time()),
        ).fetchone()
        if not ok:
            return False
        c.executemany("INSERT INTO passages VALUES(?,?,?,?,?,?,?)", passages(job, result))
        c.execute(
            """UPDATE jobs SET result=?,facts=?,pages=?,warnings=?,published=lease,
            state='Ready',stage='complete',lease=NULL WHERE id=?""",
            (blob, json.dumps(facts), len(result["pages"]), len(result["warnings"]), job["id"]),
        )
        c.execute(
            "UPDATE clients SET version=version+1 WHERE id=? AND firm=?", (job["client"], job["firm"])
        )
    return True


def process(job):
    from .extract import Invalid, extract

    dest = DATA / "uploads" / job["id"] / job["lease"]
    done = False
    stage = "extraction"
    try:
        dest.mkdir(mode=0o700)
        result = extract(job, dest)
        stage = "indexing"
        with db(True) as c:
            if not c.execute(
                "UPDATE jobs SET stage=? WHERE id=? AND lease=? AND due>?",
                (stage, job["id"], job["lease"], time.time()),
            ).rowcount:
                return
        done = publish(job, result)
    except Invalid as e:
        fail(job, str(e), True)
    except Exception as e:
        print(f"{stage} error: {type(e).__name__}", file=sys.stderr, flush=True)
        fail(
            job,
            "Check local OCR and storage, then retry."
            if stage == "extraction"
            else "Index unavailable. Check disk space and retry.",
        )
    finally:
        if not done:
            shutil.rmtree(dest, ignore_errors=True)


def supervise(parent=None):
    init()
    active = {}
    heartbeat = DATA / "worker.alive"
    next_beat = 0
    try:
        while parent is None or os.getppid() == parent:
            if time.monotonic() >= next_beat:
                heartbeat.touch(mode=0o600)
                next_beat = time.monotonic() + 5
            for p, (job, end) in list(active.items()):
                if p.poll() is None and time.monotonic() < end:
                    continue
                if p.poll() is None:
                    os.killpg(p.pid, signal.SIGKILL)
                    p.wait()
                if p.returncode:
                    fail(job, "Worker stopped or timed out. Try a smaller file.")
                active.pop(p)
            while len(active) < 2:
                job = claim()
                if not job:
                    break
                p = subprocess.Popen(
                    [sys.executable, "-m", "desk.worker", job["id"], job["lease"]], start_new_session=True
                )
                active[p] = (job, time.monotonic() + TIMEOUT)
            time.sleep(0.4)
    finally:
        for p, (job, _) in active.items():
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
            fail(job, "Worker restarted. Retry if needed.")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (3 * 1024**3, 3 * 1024**3))
        os.environ.update(OPENBLAS_NUM_THREADS="1", OMP_THREAD_LIMIT="1")
        with db() as c:
            row = c.execute("SELECT * FROM jobs WHERE id=? AND lease=?", sys.argv[1:]).fetchone()
        if row:
            process(dict(row))
    else:

        def stop(*_):
            raise SystemExit

        signal.signal(signal.SIGTERM, stop)
        supervise(int(sys.argv[1]) if len(sys.argv) == 2 else None)

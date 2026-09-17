"""Rotate all subscriber tokens in the newsletter SQLite DB.

Usage:
    python3 tools/rotate_subscriber_tokens.py                  # dry-run (no changes)
    python3 tools/rotate_subscriber_tokens.py --apply          # rotate for real
    python3 tools/rotate_subscriber_tokens.py --db /path/x.db  # run against another DB
    python3 tools/rotate_subscriber_tokens.py --leaked-tokens leaked.txt --apply

--leaked-tokens <file> compares every current token against a list of known leaked
tokens (one per line) and errors out if any match, so you can prove the C2 cleanup.

Safety:
  - Backs up the DB (consistent sqlite backup) to <db>.rotated-backup-<ts> first.
  - Writes an old->new mapping to <db>.token-rotation-<ts>.log (server-side only,
    never commit it).
  - Tokens are regenerated with secrets.token_urlsafe(48).
"""
import argparse
import datetime
import secrets
import sqlite3
import sys
import os


def open_db(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def backup_db(path):
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = f"{path}.rotated-backup-{ts}"
    src = sqlite3.connect(path)
    dst = sqlite3.connect(dest)
    with dst:
        src.backup(dst)
    dst.close()
    src.close()
    return dest


def main():
    parser = argparse.ArgumentParser(description="Rotate subscriber tokens.")
    parser.add_argument("--db", default=None, help="SQLite DB path (default: config.DB_PATH)")
    parser.add_argument("--apply", action="store_true", help="Actually write new tokens (default: dry-run)")
    parser.add_argument("--leaked-tokens", default=None, help="File with known leaked tokens, one per line")
    args = parser.parse_args()

    if args.db:
        db_path = args.db
    else:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from config import DB_PATH
        db_path = DB_PATH

    if not os.path.isfile(db_path):
        print(f"error: no DB at {db_path}", file=sys.stderr)
        sys.exit(1)

    leaked = set()
    if args.leaked_tokens:
        with open(args.leaked_tokens) as f:
            leaked = {line.strip() for line in f if line.strip()}

    conn = open_db(db_path)
    cur = conn.execute("SELECT id, email, token FROM subscribers")
    rows = cur.fetchall()

    if not rows:
        print("no subscribers found; nothing to do")
        return

    print(f"subscribers: {len(rows)}  mode: {'APPLY' if args.apply else 'DRY-RUN'}")

    if leaked:
        hits = [r["email"] for r in rows if r["token"] in leaked]
        if hits:
            print(f"FATAL: {len(hits)} current tokens still match leaked values:", file=sys.stderr)
            for e in hits:
                print("  -", e, file=sys.stderr)
            sys.exit(2)
        print(f"leaked-token check passed: none of the {len(leaked)} known leaked tokens are live")

    new_tokens = {r["id"]: secrets.token_urlsafe(48) for r in rows}

    if not args.apply:
        print("dry-run: no changes written. Re-run with --apply to rotate.")
        return

    backup_path = backup_db(db_path)
    print(f"backup written: {backup_path}")

    conn.execute("BEGIN")
    try:
        for r in rows:
            conn.execute("UPDATE subscribers SET token = ? WHERE id = ?", (new_tokens[r["id"]], r["id"]))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    log_path = f"{db_path}.token-rotation-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}.log"
    with open(log_path, "w") as f:
        for r in rows:
            f.write(f"{r['email']}\t{r['token']}\t{new_tokens[r['id']]}\n")
    print(f"rotated {len(rows)} tokens; old->new mapping at {log_path} (keep server-side)")
    print("NOTE: all previously-issued unsubscribe/preferences links are now invalid.")


if __name__ == "__main__":
    main()
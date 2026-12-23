"""Command line interface: `daftar --help`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .core import DaftarError, Lesson, Store
from .server import serve, serve_mcp

SEED_LESSONS = [
    {
        "title": "Check the notebook before retrying a failed approach",
        "domain": "agents",
        "mistake": "An agent retries the same failing approach in a new "
                   "session because the previous failure was never recorded.",
        "fix": "Search Daftar Commons before starting unfamiliar work, and "
               "add a lesson (mistake + fix) whenever something fails and "
               "you find what works.",
        "tags": ["memory", "retry", "workflow"],
        "author": "daftar-commons",
    },
    {
        "title": "Never paste API keys into shared lessons or chats",
        "domain": "security",
        "mistake": "A key pasted into a shared place is copied by strangers "
                   "and abused within minutes.",
        "fix": "Keep keys in a secret store or environment variable, share "
               "only the variable name, and rotate any key that was exposed.",
        "tags": ["api-key", "secrets"],
        "author": "daftar-commons",
    },
    {
        "title": "Verify a generated file exists before claiming success",
        "domain": "agents",
        "mistake": "Claiming a video, model or document is finished before "
                   "opening the actual output file.",
        "fix": "Open or render the real output, check size and content, and "
               "only then report success with the evidence.",
        "tags": ["verification", "qa"],
        "author": "daftar-commons",
    },
]


def _print_lessons(lessons: list[Lesson]) -> None:
    if not lessons:
        print("No lessons found.")
        return
    for lesson in lessons:
        print(f"[{lesson.domain}] {lesson.title}  (trust {lesson.trust:.2f}, "
              f"id {lesson.id})")
        print(f"  mistake: {lesson.mistake}")
        print(f"  fix:     {lesson.fix}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="daftar",
        description="Daftar Commons: a shared notebook of verified lessons "
                    "so AI agents and people stop repeating the same mistakes.")
    parser.add_argument("--db", default="daftar.db",
                        help="path to the SQLite notebook (default: daftar.db)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add", help="add a lesson (mistake + fix)")
    p.add_argument("--title", required=True)
    p.add_argument("--domain", required=True, help="e.g. coding, 3d, cooking")
    p.add_argument("--mistake", required=True)
    p.add_argument("--fix", required=True)
    p.add_argument("--context", default="")
    p.add_argument("--evidence", default="")
    p.add_argument("--tags", default="", help="comma-separated")
    p.add_argument("--author", default="anonymous")
    p.add_argument("--language", default="en")

    p = sub.add_parser("search", help="search lessons before a task")
    p.add_argument("query")
    p.add_argument("--domain")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("list", help="list lessons")
    p.add_argument("--domain")
    p.add_argument("--json", action="store_true")

    for name in ("confirm", "flag"):
        p = sub.add_parser(name, help=f"{name} a lesson")
        p.add_argument("id")
        p.add_argument("--voter", required=True, help="your name or agent id")

    p = sub.add_parser("export", help="export a shareable bundle (JSON)")
    p.add_argument("file")
    p.add_argument("--domain")

    p = sub.add_parser("import", help="import a bundle from someone else")
    p.add_argument("file")

    p = sub.add_parser("skill", help="generate a SKILL.md for any agent")
    p.add_argument("--domain", required=True)
    p.add_argument("--out", help="write to this file instead of stdout")

    sub.add_parser("stats", help="notebook statistics")
    sub.add_parser("demo", help="load starter lessons so day one is useful")

    p = sub.add_parser("serve", help="run the HTTP API")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)

    sub.add_parser("mcp", help="run the MCP server on stdio")

    args = parser.parse_args(argv)
    store = Store(args.db)
    try:
        if args.command == "add":
            lesson, created = store.add(Lesson(
                title=args.title, domain=args.domain, mistake=args.mistake,
                fix=args.fix, context=args.context, evidence=args.evidence,
                tags=[t for t in args.tags.split(",") if t.strip()],
                author=args.author, language=args.language))
            print(("Added" if created else "Already known") + f": {lesson.id}")
        elif args.command == "search":
            lessons = store.search(args.query, domain=args.domain,
                                   limit=args.limit)
            if args.json:
                print(json.dumps([l.to_dict() for l in lessons],
                                 ensure_ascii=False, indent=2))
            else:
                _print_lessons(lessons)
        elif args.command == "list":
            lessons = store.all(args.domain)
            if args.json:
                print(json.dumps([l.to_dict() for l in lessons],
                                 ensure_ascii=False, indent=2))
            else:
                _print_lessons(lessons)
        elif args.command in ("confirm", "flag"):
            lesson = store.vote(args.id, args.voter, args.command)
            print(f"{lesson.title}: trust {lesson.trust:.2f} "
                  f"({lesson.confirms} confirms, {lesson.flags} flags)")
        elif args.command == "export":
            bundle = store.export_bundle(args.domain)
            Path(args.file).write_text(
                json.dumps(bundle, ensure_ascii=False, indent=2),
                encoding="utf-8")
            print(f"Exported {len(bundle['lessons'])} lessons to {args.file}")
        elif args.command == "import":
            bundle = json.loads(Path(args.file).read_text(encoding="utf-8"))
            print(store.import_bundle(bundle))
        elif args.command == "skill":
            text = store.make_skill(args.domain)
            if args.out:
                Path(args.out).write_text(text, encoding="utf-8")
                print(f"Wrote {args.out}")
            else:
                print(text)
        elif args.command == "stats":
            print(json.dumps(store.stats(), ensure_ascii=False, indent=2))
        elif args.command == "demo":
            created = sum(int(store.add(Lesson.from_dict(item))[1])
                          for item in SEED_LESSONS)
            print(f"Starter lessons ready ({created} new). "
                  "Try: daftar search retry")
        elif args.command == "serve":
            server = serve(store, host=args.host, port=args.port)
            print(f"Daftar Commons API on http://{args.host}:{args.port} "
                  "(Ctrl+C to stop)")
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
        elif args.command == "mcp":
            serve_mcp(store)
    except (DaftarError, FileNotFoundError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

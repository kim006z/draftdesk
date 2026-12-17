"""Command line entry point: ``python -m draftdesk build --data-dir ...``."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

from . import dataset, export, grid


def cmd_build(args: argparse.Namespace) -> int:
    data_dir = pathlib.Path(args.data_dir).expanduser().resolve()
    if not (data_dir / "lol" / "series.csv").exists():
        print(f"no GRID data at {data_dir}", file=sys.stderr)
        return 2

    games_path = pathlib.Path(args.dataset)
    if games_path.exists() and not args.refresh:
        games = dataset.read_dataset(games_path)
    else:
        games = dataset.build_dataset(data_dir)
        dataset.write_dataset(games, games_path)

    rosters = list(grid.read_meta_rosters(data_dir))
    summary = export.build(games, rosters, pathlib.Path(args.out))
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    data_dir = pathlib.Path(args.data_dir).expanduser().resolve()
    games = dataset.build_dataset(data_dir, limit=args.limit)
    for game in games[: args.show]:
        picks = ", ".join(champion for _, champion, _ in game.picks)
        print(f"{game.started_at}  {game.blue_team} (blue) vs {game.red_team} (red)  patch {game.patch}")
        print(f"  picks: {picks}")
        print(f"  winner: {game.blue_team if game.blue_won else game.red_team}")
    print(f"{len(games)} games read")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="draftdesk", description="DraftDesk data pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="build the web app's static data")
    build.add_argument("--data-dir", default="../stl-hackathon-2026-grid-starter")
    build.add_argument("--dataset", default="build/games.jsonl")
    build.add_argument("--out", default="web/data")
    build.add_argument("--refresh", action="store_true", help="re-read the GRID feeds")
    build.set_defaults(func=cmd_build)

    inspect = sub.add_parser("inspect", help="print a few parsed games")
    inspect.add_argument("--data-dir", default="../stl-hackathon-2026-grid-starter")
    inspect.add_argument("--limit", type=int, default=3)
    inspect.add_argument("--show", type=int, default=2)
    inspect.set_defaults(func=cmd_inspect)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

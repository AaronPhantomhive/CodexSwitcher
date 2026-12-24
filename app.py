import sys

if __name__ == "__main__":
    if sys.argv[1:] == ["--relay"]:
        from switcher.routing import serve

        serve()
    else:
        from switcher.ui import run

        raise SystemExit(run())

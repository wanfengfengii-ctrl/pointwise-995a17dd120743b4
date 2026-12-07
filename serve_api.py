import argparse
from contextlib import ExitStack
from tempfile import TemporaryDirectory

from lesson.http import DeskHandler, DeskServer, initialize_desk


class ReadyHandler(DeskHandler):
    def do_GET(self):
        if self.path == "/ready":
            self._write_json(200, {"status": "ready"})
        else:
            super().do_GET()


def main():
    parser = argparse.ArgumentParser(description="启动双镜观察台")
    parser.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--data")
    args = parser.parse_args()
    with ExitStack() as stack:
        root = args.data or stack.enter_context(TemporaryDirectory(prefix="microscope-"))
        desk = stack.enter_context(initialize_desk(root))
        server = stack.enter_context(DeskServer((args.host, args.port), desk))
        server.RequestHandlerClass = ReadyHandler
        server.serve_forever()


if __name__ == "__main__":
    main()

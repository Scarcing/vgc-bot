import json
import queue
import subprocess
import threading


class Bridge:
    def __init__(self, node, root, log_path, script='tools/showdown_bridge.cjs', env=None):
        self.log = log_path.open('a', encoding='utf-8')
        self.process = subprocess.Popen([node, '--max-old-space-size=2048', script], env=env,
                                        cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=self.log, text=True, encoding='utf-8', bufsize=1,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
        self.messages = queue.Queue(maxsize=32)
        def read():
            try:
                for line in self.process.stdout:
                    self.messages.put(json.loads(line))
            except Exception as exc:
                self.messages.put({'type': 'fatal', 'message': str(exc)})
            finally:
                self.messages.put({'type': 'eof'})
        self.thread = threading.Thread(target=read, daemon=True)
        self.thread.start()
        msg = self.receive()
        if msg['type'] != 'ready': raise RuntimeError(str(msg))

    def send(self, data):
        self.process.stdin.write(json.dumps(data) + '\n')
        self.process.stdin.flush()

    def receive(self, timeout=30):
        try: msg = self.messages.get(timeout=timeout)
        except queue.Empty: raise TimeoutError('Showdown bridge did not respond in 30 seconds')
        if msg['type'] in ('fatal', 'eof', 'battle_error'):
            raise RuntimeError(str(msg))
        return msg

    def close(self):
        if self.process.poll() is None:
            try:
                self.send({'type': 'quit'})
                self.process.wait(timeout=3)
            except Exception:
                self.process.kill()
                self.process.wait(timeout=3)
        self.log.close()
        if self.process.stdin: self.process.stdin.close()
        if self.process.stdout: self.process.stdout.close()

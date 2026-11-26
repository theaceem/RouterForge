"""SSH-транспорт для RouterForge (paramiko). Отдельный модуль, чтобы ядро тестировалось без сети."""

import socket
import time


class TransportError(Exception):
    """Нет связи с роутером (сеть, порт, таймаут)."""


class AuthError(TransportError):
    """Роутер отвечает, но пароль не подошёл."""


class ParamikoTransport:
    """Одно SSH-соединение. Скрипты передаются через stdin команды `sh -s`,
    поэтому любые символы в паролях и ссылках не ломают команду."""

    def __init__(self, host, passwords, user="root", port=22, connect_timeout=8):
        try:
            import paramiko
        except ImportError as exc:  # pragma: no cover
            raise TransportError(
                "Не установлен paramiko. Запустите install_deps.bat или выполните: pip install paramiko"
            ) from exc
        self._paramiko = paramiko
        self.host = host
        try:
            sock = socket.create_connection((host, port), timeout=connect_timeout)
        except OSError as exc:
            raise TransportError(f"{host}:{port} недоступен ({exc})") from exc
        try:
            self._t = paramiko.Transport(sock)
            self._t.banner_timeout = 15
            self._t.start_client(timeout=15)
            self._t.set_keepalive(15)
            self._authenticate(user, passwords)
        except AuthError:
            self._safe_close()
            raise
        except Exception as exc:
            self._safe_close()
            raise TransportError(f"SSH-соединение не установилось: {exc}") from exc

    def _authenticate(self, user, passwords):
        pk = self._paramiko
        last = None
        # У свежего OpenWrt пароля нет: сервер принимает вход без аутентификации.
        try:
            self._t.auth_none(user)
        except (pk.BadAuthenticationType, pk.AuthenticationException) as exc:
            last = exc
        if self._t.is_authenticated():
            return
        tried = []
        for pw in passwords:
            if pw in tried:
                continue
            tried.append(pw)
            try:
                self._t.auth_password(user, pw)
            except pk.AuthenticationException as exc:
                last = exc
                continue
            if self._t.is_authenticated():
                return
        raise AuthError(f"Пароль не подошёл ({last})")

    def run(self, script, timeout=60, on_line=None):
        """Выполнить скрипт на роутере. Возвращает (код, вывод stdout+stderr).
        on_line(строка) вызывается по мере поступления вывода (для длинных установок)."""
        import codecs
        try:
            chan = self._t.open_session(timeout=20)
            chan.set_combine_stderr(True)
            chan.exec_command("sh -s")
            chan.sendall(script.encode("utf-8"))
            chan.shutdown_write()
        except Exception as exc:
            raise TransportError(f"Не удалось выполнить команду: {exc}") from exc
        dec = codecs.getincrementaldecoder("utf-8")("replace")
        text, pending = [], ""

        def feed(data):
            nonlocal pending
            chunk = dec.decode(data)
            text.append(chunk)
            if on_line:
                pending += chunk
                *lines, pending = pending.split("\n")
                for ln in lines:
                    ln = ln.rstrip("\r")
                    if ln.strip():
                        on_line(ln)

        deadline = time.monotonic() + timeout
        try:
            while True:
                if chan.recv_ready():
                    feed(chan.recv(65536))
                    continue
                if chan.exit_status_ready():
                    while chan.recv_ready():
                        feed(chan.recv(65536))
                    break
                if time.monotonic() > deadline:
                    chan.close()
                    return 124, "".join(text) + "\n[таймаут команды]"
                time.sleep(0.05)
            code = chan.recv_exit_status()
        except Exception as exc:
            raise TransportError(f"Связь оборвалась во время команды: {exc}") from exc
        if on_line and pending.strip():
            on_line(pending.strip())
        return code, "".join(text)

    def put_file(self, remote_path, data, on_progress=None):
        """Залить файл на роутер через `cat > файл` (sftp на OpenWrt обычно нет)."""
        try:
            chan = self._t.open_session(timeout=20)
            chan.set_combine_stderr(True)
            chan.exec_command("cat > '%s'" % remote_path.replace("'", ""))
            view = memoryview(data)
            sent, step = 0, 256 * 1024
            while sent < len(view):
                chan.sendall(view[sent:sent + step])
                sent += step
                if on_progress:
                    on_progress(min(sent, len(view)), len(view))
            chan.shutdown_write()
            code = chan.recv_exit_status()
        except Exception as exc:
            raise TransportError(f"Не удалось залить файл: {exc}") from exc
        if code != 0:
            raise TransportError(f"Запись файла на роутер завершилась кодом {code}")

    def _safe_close(self):
        try:
            self._t.close()
        except Exception:
            pass

    def close(self):
        self._safe_close()


def make_paramiko_transport(host, passwords):
    return ParamikoTransport(host, passwords)

"""Exercise the public update HTTPS button in a fresh process, without GitHub traffic."""
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def probe():
    # Include the normal application's imports (including Python's SSL library).
    from bmk_studio import app as studio_app, update_dialog, update_network
    from PySide6.QtNetwork import QTcpServer, QHostAddress, QSslSocket
    from PySide6.QtWidgets import QApplication

    _ = studio_app
    app = QApplication([])
    server = QTcpServer()
    assert server.listen(QHostAddress.SpecialAddress.LocalHost, 0)
    hellos = []
    sockets = []

    def incoming():
        socket = server.nextPendingConnection()
        sockets.append(socket)

        def reject_handshake():
            data = bytes(socket.readAll())
            if data:
                hellos.append(data)
                socket.abort()

        socket.readyRead.connect(reject_handshake)

    server.newConnection.connect(incoming)

    url = f'https://127.0.0.1:{server.serverPort()}/'
    update_dialog.API_URL = url
    dialog = update_dialog.UpdateDialog()
    button = dialog.check
    pending = lambda: dialog.reply is not None

    dialog.show()
    button.click()
    deadline = time.monotonic() + 10
    while pending() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    assert not pending(), 'HTTPS failure did not complete'
    # A real TLS ClientHello must be sent, then the UI must recover from the
    # closed handshake without accepting a plaintext or untrusted response.
    assert hellos and hellos[0].startswith(b'\x16\x03'), hellos
    assert button.isEnabled()
    assert '연결 문제' in dialog.status.text()
    if os.name == 'nt':
        assert QSslSocket.activeBackend() == 'schannel'
        # Missing/broken Schannel must show an error, never fall back to the
        # conflicting OpenSSL DLLs or leave the request button disabled.
        with patch.object(update_network, 'QSslSocket') as ssl_socket:
            ssl_socket.setActiveBackend.return_value = False
            button.click()
            assert not pending() and button.isEnabled()
            assert 'Windows 보안 연결' in dialog.status.text()
    dialog.reject()
    app.processEvents()
    server.close()


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'update':
        probe()
    else:
        result = subprocess.run([sys.executable, __file__, 'update'], capture_output=True, timeout=20)
        assert result.returncode == 0, (result.returncode, result.stdout, result.stderr)
        print('Public update TLS initialization, failed handshake and unavailable backend checks passed')

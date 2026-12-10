import json

from braindj.vdj.os2l import Os2lParser


def test_splits_concatenated_messages_across_arbitrary_chunks():
    msgs = [{"evt": "cmd", "id": 1, "param": 42.5},
            {"evt": "beat", "change": False, "pos": 42, "bpm": 120.0},
            {"evt": "btn", "name": "àè", "state": "on"}]
    stream = "".join(json.dumps(m, ensure_ascii=False) for m in msgs).encode("utf-8")
    for size in (1, 2, 3, 7, len(stream)):
        parser, got = Os2lParser(), []
        for i in range(0, len(stream), size):
            got += parser.feed(stream[i:i + size])
        assert got == msgs, size


def test_skips_noise_between_messages():
    parser = Os2lParser()
    assert parser.feed(b'xx\r\n{"evt":"cmd","id":2,"param":1} \n{"evt":"cmd"') == [{"evt": "cmd", "id": 2, "param": 1}]
    assert parser.feed(b',"id":3,"param":0}') == [{"evt": "cmd", "id": 3, "param": 0}]


def test_qt_server_receives_messages():
    from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
    from PySide6.QtNetwork import QTcpSocket

    from braindj.vdj.os2l import _make_server

    app = QCoreApplication.instance() or QCoreApplication([])
    server = _make_server()(port=7799)
    got, loop = [], QEventLoop()
    server.message.connect(lambda m: (got.append(m), loop.quit()))
    client = QTcpSocket()
    client.connectToHost("127.0.0.1", 7799)
    assert client.waitForConnected(2000)
    client.write(b'{"evt":"cmd","id":9,"param":50.0}')
    QTimer.singleShot(2000, loop.quit)
    loop.exec()
    assert got == [{"evt": "cmd", "id": 9, "param": 50.0}]
    client.close()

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



def test_a_broken_message_does_not_hold_the_next_ones():
    parser = Os2lParser()
    assert parser.feed(b'{"evt":"cmd","id":1,"param":-nan(ind)}{"evt":"cmd","id":2,"param":5}') == [
        {"evt": "cmd", "id": 2, "param": 5}]
    assert parser.feed(b'{"evt":"cmd","id":2,"param":6}') == [{"evt": "cmd", "id": 2, "param": 6}]

def test_server_receives_messages_and_survives_handler_errors():
    import socket
    import threading

    from braindj.vdj.os2l import Os2lServer

    got, done = [], threading.Event()

    def on_message(m):
        if m["id"] == 1:
            raise RuntimeError("handler bug")
        got.append(m)
        done.set()

    server = Os2lServer(on_message, port=7799)
    with socket.create_connection(("127.0.0.1", 7799)) as client:
        client.sendall(b'{"evt":"cmd","id":1,"param":0}{"evt":"cmd","id":9,"param":50.0}')
        assert done.wait(2)
    server.close()
    assert got == [{"evt": "cmd", "id": 9, "param": 50.0}]
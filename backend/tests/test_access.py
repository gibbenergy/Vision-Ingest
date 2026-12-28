"""Only this computer and the app's own page can use the server."""
import socket

import pytest

import config
import run
import wait_until_closed


OWN_PAGES = [
    f"http://{name}:{port}"
    for name in ("localhost", "127.0.0.1")
    for port in config.PORTS.values()
]


def test_the_server_only_listens_on_this_computer():
    assert config.HOST == "127.0.0.1"
    start_file = (config.BASE_DIR.parent / "start.bat").read_text(encoding="utf-8")
    assert "run.py" in start_file
    assert "--host" not in start_file and "uvicorn" not in start_file


def test_the_server_starts_on_its_own_address(monkeypatch):
    started = {}
    monkeypatch.setattr(run, "port_is_taken", lambda port: False)
    monkeypatch.setattr(run.uvicorn, "run", lambda app, **options: started.update(options))
    run.start()
    assert (started["host"], started["port"]) == ("127.0.0.1", config.PORTS["server"])


def test_a_taken_port_gives_a_clear_error(monkeypatch):
    monkeypatch.setattr(run.uvicorn, "run", lambda *args, **options: pytest.fail("the server started anyway"))
    with socket.create_server(("127.0.0.1", 0)) as other_program:
        port = other_program.getsockname()[1]
        monkeypatch.setitem(run.PORTS, "server", port)
        with pytest.raises(SystemExit, match=f"Port {port} is already in use"):
            run.start()


def test_starting_again_waits_until_the_old_windows_are_closed(monkeypatch, capsys):
    """An old server that stays open would answer the new page."""
    with socket.create_server(("127.0.0.1", 0)) as server, socket.create_server(("127.0.0.1", 0)) as screen:
        ports = {"server": server.getsockname()[1], "screen": screen.getsockname()[1]}
        messages = []

        def close_one_window(_seconds):
            messages.append(capsys.readouterr().out)
            (server if len(messages) == 1 else screen).close()

        monkeypatch.setattr(wait_until_closed.time, "sleep", close_one_window)
        wait_until_closed.wait(ports)

    both, only_screen = messages
    assert "VisionIngest - Backend" in both and "VisionIngest - Frontend" in both
    assert "VisionIngest - Backend" not in only_screen and "VisionIngest - Frontend" in only_screen


def test_starting_the_app_when_it_is_closed_asks_nothing(monkeypatch, capsys):
    monkeypatch.setattr(wait_until_closed, "port_is_taken", lambda port: False)
    wait_until_closed.wait(config.PORTS)
    assert capsys.readouterr().out == ""


def test_ports_are_uncommon_and_different():
    assert all(20000 <= port <= 48000 for port in config.PORTS.values())
    assert config.PORTS["server"] != config.PORTS["screen"]


@pytest.mark.parametrize("page", OWN_PAGES)
def test_own_page_is_accepted(client, page):
    test_client, adapter, _model, _temp_dir = client
    response = test_client.post("/api/ocr/unload", headers={"Origin": page})
    assert response.status_code == 200
    assert not adapter.is_loaded()


@pytest.mark.parametrize("page", ["https://evil.example", "http://127.0.0.1:9999", "null"])
def test_other_websites_are_refused(client, page):
    test_client, adapter, _model, _temp_dir = client
    response = test_client.post("/api/ocr/unload", headers={"Origin": page})
    assert response.status_code == 403
    assert adapter.is_loaded(), "the request was refused but still carried out"
    assert "access-control-allow-origin" not in response.headers


def test_other_names_for_this_computer_are_refused(client):
    test_client, _adapter, _model, _temp_dir = client
    assert test_client.get("/api/health", headers={"Host": "evil.example"}).status_code == 400
    assert test_client.get("/api/health", headers={"Host": "localhost:8000"}).status_code == 200

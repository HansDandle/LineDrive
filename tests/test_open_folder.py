import os

import pytest


@pytest.fixture
def client(dvr, monkeypatch):
    monkeypatch.setattr(dvr.config, "is_configured", lambda: True)
    return dvr.app.test_client()


def test_docker_has_no_open_folder_button(dvr, client, monkeypatch):
    monkeypatch.setattr(dvr, "IN_DOCKER", True)
    assert 'id="openFolderBtn"' not in client.get("/").get_data(as_text=True)
    r = client.post("/open_recordings_folder")
    assert r.status_code == 400 and dvr.SAVE_DIR in r.get_json()["error"]


def test_windows_opens_the_folder(dvr, client, monkeypatch):
    opened = []
    monkeypatch.setattr(dvr, "IN_DOCKER", False)
    monkeypatch.setattr(os, "startfile", opened.append, raising=False)
    assert 'id="openFolderBtn"' in client.get("/").get_data(as_text=True)
    assert client.post("/open_recordings_folder").get_json()["status"] == "ok"
    assert opened == [dvr.SAVE_DIR]


def test_linux_needs_a_desktop(dvr, monkeypatch):
    monkeypatch.setattr(dvr, "IN_DOCKER", False)
    monkeypatch.delattr(os, "startfile", raising=False)
    monkeypatch.setattr(dvr.sys, "platform", "linux")
    monkeypatch.setattr(dvr.shutil, "which", lambda name: "/usr/bin/" + name)
    started = []
    monkeypatch.setattr(dvr.subprocess, "Popen", started.append)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert dvr.folder_opener() is None
    monkeypatch.setenv("DISPLAY", ":0")
    dvr.folder_opener()("/recordings")
    assert started == [["xdg-open", "/recordings"]]

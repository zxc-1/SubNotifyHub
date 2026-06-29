from __future__ import annotations

import socket

import scripts.runtime_baseline as runtime_baseline


def test_runtime_compose_ports_follow_selected_host_port() -> None:
    assert runtime_baseline._rewrite_runtime_ports(["8001:8000"], host_port=49123) == ["49123:8000"]


def test_runtime_compose_ports_add_mapping_when_source_has_no_port() -> None:
    assert runtime_baseline._rewrite_runtime_ports([], host_port=49124) == ["49124:8000"]


def test_base_url_with_port_rewrites_default_port() -> None:
    assert runtime_baseline._base_url_with_port("http://127.0.0.1:8001", 49125) == "http://127.0.0.1:49125"


def test_host_port_probe_matches_docker_zero_address_binding() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("0.0.0.0", 0))
        occupied_port = int(sock.getsockname()[1])

        assert runtime_baseline._can_bind_host_port(occupied_port) is False

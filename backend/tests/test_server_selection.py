from scripts.probe_member1_servers import choose_idle


def server(host, *, utilization=0, free=24000, load=1, ram=32):
    return {"host": host, "reachable": True, "disk_free_gib": 100, "available_ram_gib": ram,
            "cpus": 32, "load_1m": load,
            "gpus": [{"index": 0, "free_mib": free, "utilization_percent": utilization}]}


def test_busy_first_server_yields_to_idle_second_gpu():
    first, second = server("teacher-server", utilization=95), server("teacher-server2")
    second["gpus"][0]["index"] = 1
    assert choose_idle([first, second])["host"] == "teacher-server2"
    assert choose_idle([first, second])["gpu"] == 1


def test_no_server_is_selected_when_gpu_ram_cpu_or_connection_is_unavailable():
    assert choose_idle([server("busy", utilization=80), server("ram", ram=2), server("vram", free=500),
                        server("cpu", load=40), {"host": "offline", "reachable": False}]) is None


def test_low_normalized_cpu_load_preferred_before_extra_gpu_memory():
    assert choose_idle([server("light", load=1), server("loaded", load=20, free=48000)])["host"] == "light"

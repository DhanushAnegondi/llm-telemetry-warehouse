import signal
import subprocess
import sys

FAKE_LOOP = "\n".join(
    [
        "import sys, time",
        "from pathlib import Path",
        "from telemetry import __main__ as entry",
        "def loop(argv):",
        "    try:",
        "        print('ready', flush=True)",
        "        time.sleep(60)",
        "    finally:",
        "        Path(argv[0]).write_text('closed')",
        "entry.COMMANDS['lander'] = loop",
        "raise SystemExit(entry.main(['lander', sys.argv[1]]))",
    ]
)


def test_sigterm_ends_a_running_command_cleanly_with_exit_0(tmp_path):
    marker = tmp_path / "closed"
    proc = subprocess.Popen(
        [sys.executable, "-c", FAKE_LOOP, str(marker)], stdout=subprocess.PIPE, text=True
    )
    assert proc.stdout.readline().strip() == "ready"
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=10) == 0
    assert marker.read_text() == "closed"

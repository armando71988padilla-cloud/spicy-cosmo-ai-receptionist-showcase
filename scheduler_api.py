#!/usr/bin/env python3
import json
import subprocess
import sys


def emit(payload, code=0):
    print(json.dumps(payload, indent=2))
    sys.exit(code)


def run_passthrough(cmd, fail_message):
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True
    )

    if proc.returncode != 0:
        emit({
            "ok": False,
            "error": proc.stdout.strip() or proc.stderr.strip() or fail_message
        }, proc.returncode)

    out = proc.stdout.strip()
    if out:
        print(out)
    else:
        print(json.dumps({"ok": True}, indent=2))
    sys.exit(0)


def run_wrapped_message(cmd, fail_message):
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True
    )

    if proc.returncode != 0:
        emit({
            "ok": False,
            "error": proc.stdout.strip() or proc.stderr.strip() or fail_message
        }, proc.returncode)

    emit({
        "ok": True,
        "message": proc.stdout.strip()
    }, 0)


if len(sys.argv) < 2:
    emit({
        "ok": False,
        "error": "usage: ./scheduler_api.py slots YYYY-MM-DD service_id"
    }, 1)

action = sys.argv[1]

if action == "slots":
    if len(sys.argv) != 4:
        emit({
            "ok": False,
            "error": "usage: ./scheduler_api.py slots YYYY-MM-DD service_id"
        }, 1)

    run_passthrough(
        ["./list_slots_json.py", sys.argv[2], sys.argv[3]],
        "slots command failed"
    )

if action == "book":
    if len(sys.argv) not in (8, 9):
        emit({
            "ok": False,
            "error": "usage: ./scheduler_api.py book YYYY-MM-DD barber_id service_id HH:MM client_name phone [notes]"
        }, 1)

    cmd = [
        "./book_appointment.py",
        sys.argv[2],
        sys.argv[3],
        sys.argv[4],
        sys.argv[5],
        sys.argv[6],
        sys.argv[7],
    ]
    if len(sys.argv) == 9:
        cmd.append(sys.argv[8])

    run_wrapped_message(cmd, "book command failed")

if action == "cancel":
    if len(sys.argv) != 3:
        emit({
            "ok": False,
            "error": "usage: ./scheduler_api.py cancel appointment_id"
        }, 1)

    run_wrapped_message(
        ["./cancel_appointment.py", sys.argv[2]],
        "cancel command failed"
    )

if action == "reschedule":
    if len(sys.argv) != 6:
        emit({
            "ok": False,
            "error": "usage: ./scheduler_api.py reschedule appointment_id YYYY-MM-DD barber_id HH:MM"
        }, 1)

    run_wrapped_message(
        ["./reschedule_appointment.py", sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]],
        "reschedule command failed"
    )

if action == "schedule":
    if len(sys.argv) not in (3, 4):
        emit({
            "ok": False,
            "error": "usage: ./scheduler_api.py schedule YYYY-MM-DD [barber_id]"
        }, 1)

    run_passthrough(
        ["./day_schedule_json.py"] + sys.argv[2:],
        "schedule command failed"
    )

if action == "update_notes":
    if len(sys.argv) not in (3, 4):
        emit({
            "ok": False,
            "error": "usage: ./scheduler_api.py update_notes appointment_id [notes]"
        }, 1)

    cmd = ["./update_notes.py", sys.argv[2]]
    if len(sys.argv) == 4:
        cmd.append(sys.argv[3])

    run_wrapped_message(cmd, "update_notes command failed")

if action == "block_time":
    if len(sys.argv) not in (8, 9):
        emit({
            "ok": False,
            "error": "usage: ./scheduler_api.py block_time YYYY-MM-DD barber_id HH:MM HH:MM label status [notes]"
        }, 1)

    cmd = [
        "./block_time.py",
        sys.argv[2],
        sys.argv[3],
        sys.argv[4],
        sys.argv[5],
        sys.argv[6],
        sys.argv[7],
    ]
    if len(sys.argv) == 9:
        cmd.append(sys.argv[8])

    run_passthrough(cmd, "block_time command failed")

if action == "remove_block":
    if len(sys.argv) != 4:
        emit({
            "ok": False,
            "error": "usage: ./scheduler_api.py remove_block barber_id block_id"
        }, 1)

    run_passthrough(
        ["./remove_block.py", sys.argv[2], sys.argv[3]],
        "remove_block command failed"
    )

emit({
    "ok": False,
    "error": f"unknown action: {action}"
}, 2)

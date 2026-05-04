"""
Run once to create the appointment form on formstr.app via Nostr (Kind 30168).
Saves the generated keypair to .env so the bot can reuse it.
"""
import os
import json
from coincurve import PrivateKey
from dotenv import load_dotenv, set_key
from nostr_utils import make_event, publish_event, RELAYS

load_dotenv()

FORM_ID = "doctor-appointment"

FIELDS = [
    ["field", "name",  "text",   "Full Name",     "",          "{}"],
    ["field", "phone", "text",   "Phone Number",  "",          "{}"],
    ["field", "day",   "option", "Preferred Day", json.dumps([
        {"id": "Monday",    "label": "Monday"},
        {"id": "Tuesday",   "label": "Tuesday"},
        {"id": "Wednesday", "label": "Wednesday"},
        {"id": "Thursday",  "label": "Thursday"},
        {"id": "Friday",    "label": "Friday"},
    ]), "{}"],
    ["field", "slot",  "option", "Time Slot", json.dumps([
        {"id": "10:00 AM", "label": "10:00 AM"},
        {"id": "11:00 AM", "label": "11:00 AM"},
        {"id": "12:00 PM", "label": "12:00 PM"},
        {"id": "2:00 PM",  "label": "2:00 PM"},
        {"id": "3:00 PM",  "label": "3:00 PM"},
        {"id": "4:00 PM",  "label": "4:00 PM"},
    ]), "{}"],
]


def main():
    env_path = os.path.join(os.path.dirname(__file__), ".env")

    raw_privkey = os.getenv("NOSTR_PRIVATE_KEY")
    if raw_privkey:
        privkey = PrivateKey(bytes.fromhex(raw_privkey))
        print("Loaded existing Nostr keypair from .env")
    else:
        privkey = PrivateKey()
        set_key(env_path, "NOSTR_PRIVATE_KEY", privkey.secret.hex())
        print("Generated new keypair. Private key saved to .env")

    pubkey = privkey.public_key_xonly.format().hex()
    print(f"Form pubkey: {pubkey}")
    print(f"Form ID:     {FORM_ID}")

    tags = [["d", FORM_ID], ["name", "Doctor Appointment Booking"]] + FIELDS
    event = make_event(privkey, 30168, tags)

    print("\nPublishing form event (Kind 30168)...")
    for relay in RELAYS:
        try:
            import websocket
            ws = websocket.create_connection(relay, timeout=8)
            ws.send(json.dumps(["EVENT", event]))
            resp = ws.recv()
            ws.close()
            print(f"  {relay}: {resp[:80]}")
        except Exception as e:
            print(f"  {relay}: failed — {e}")

    set_key(env_path, "FORM_PUBKEY", pubkey)
    set_key(env_path, "FORM_ID", FORM_ID)

    print(f"\nForm URL: https://formstr.app/#/fill/{pubkey}/{FORM_ID}")
    print("FORM_PUBKEY and FORM_ID saved to .env")


if __name__ == "__main__":
    main()

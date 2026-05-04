import json
import time
import hashlib
import logging
import websocket
from coincurve import PrivateKey

logger = logging.getLogger(__name__)

RELAYS = [
    "wss://relay.damus.io",
    "wss://nos.lol",
    "wss://relay.nostr.band",
]


def make_event(privkey: PrivateKey, kind: int, tags: list, content: str = "") -> dict:
    pubkey = privkey.public_key_xonly.format().hex()
    created_at = int(time.time())
    serialized = json.dumps(
        [0, pubkey, created_at, kind, tags, content],
        separators=(",", ":"),
        ensure_ascii=False,
    )
    event_id = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    sig = privkey.sign_schnorr(bytes.fromhex(event_id)).hex()
    return {
        "id": event_id,
        "pubkey": pubkey,
        "created_at": created_at,
        "kind": kind,
        "tags": tags,
        "content": content,
        "sig": sig,
    }


def publish_event(event: dict, relays: list = RELAYS) -> bool:
    for relay in relays:
        try:
            ws = websocket.create_connection(relay, timeout=8)
            ws.send(json.dumps(["EVENT", event]))
            ws.recv()
            ws.close()
            logger.info(f"Published kind={event['kind']} to {relay}")
            return True
        except Exception as e:
            logger.warning(f"Relay {relay} failed: {e}")
    return False


def fetch_events(filter_dict: dict, relays: list = RELAYS, timeout: int = 5) -> list:
    for relay in relays:
        events = []
        try:
            ws = websocket.create_connection(relay, timeout=8)
            ws.send(json.dumps(["REQ", "sub1", filter_dict]))
            ws.settimeout(timeout)
            while True:
                raw = ws.recv()
                msg = json.loads(raw)
                if msg[0] == "EVENT":
                    events.append(msg[2])
                elif msg[0] == "EOSE":
                    break
            ws.close()
            return events
        except Exception as e:
            logger.warning(f"Fetch from {relay} failed: {e}")
    return []

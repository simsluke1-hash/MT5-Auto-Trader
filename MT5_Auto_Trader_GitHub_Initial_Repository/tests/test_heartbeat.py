from pathlib import Path

def test_heartbeat_does_not_use_client_send():
    source = (Path(__file__).parents[1] / "connectors" / "ctrader.py").read_text(encoding="utf-8")
    start = source.index("            def send_heartbeat():")
    end = source.index("            def connected(c):", start)
    heartbeat = source[start:end]
    assert "client.send(" not in heartbeat
    assert "protocol.send(ProtoHeartbeatEvent()" in heartbeat
    assert "clientMsgId=None" in heartbeat
    assert "reactor.callLater(10, send_heartbeat)" in heartbeat

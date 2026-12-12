from connectors.ctrader import unwrap_trendbar_response


class FakeTrendbarsResponse:
    def __init__(self):
        self.trendbar = []
        self.hasMore = False


class FakeProtoMessage:
    def __init__(self, decoded):
        self.decoded = decoded


class FakeCTraderError:
    errorCode = "BAD_SYMBOL"
    description = "Symbol is not available"


def test_unwraps_sdk_proto_message_envelope():
    expected = FakeTrendbarsResponse()
    envelope = FakeProtoMessage(expected)
    actual = unwrap_trendbar_response(envelope, FakeTrendbarsResponse, lambda msg: msg.decoded)
    assert actual is expected


def test_accepts_already_decoded_typed_response():
    expected = FakeTrendbarsResponse()
    actual = unwrap_trendbar_response(expected, FakeTrendbarsResponse, lambda _msg: None)
    assert actual is expected


def test_surfaces_ctrader_api_error_details():
    envelope = FakeProtoMessage(FakeCTraderError())
    try:
        unwrap_trendbar_response(envelope, FakeTrendbarsResponse, lambda msg: msg.decoded)
    except RuntimeError as exc:
        assert "BAD_SYMBOL" in str(exc)
        assert "Symbol is not available" in str(exc)
    else:
        raise AssertionError("Expected a useful cTrader API error")


def test_rejects_unexpected_decoded_payload():
    envelope = FakeProtoMessage(object())
    try:
        unwrap_trendbar_response(envelope, FakeTrendbarsResponse, lambda msg: msg.decoded)
    except RuntimeError as exc:
        assert "expected FakeTrendbarsResponse" in str(exc)
    else:
        raise AssertionError("Expected an unexpected-payload error")

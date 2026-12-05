import httpx
from okx import consts, utils
from okx.PublicData import PublicAPI


def get_instrument_response(client: PublicAPI, inst_id: str) -> httpx.Response:
    # The SDK's get_instruments() discards the response bytes needed for provenance.
    response = client.get(
        consts.INSTRUMENT_INFO,
        params={"instType": "SWAP", "instId": inst_id},
        headers=utils.get_header_no_sign(client.flag, debug=False),
    )
    response.raise_for_status()
    return response

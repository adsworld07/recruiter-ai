from recruiter_ai.twin.search_room.blocks import (
    CandidateCardBlock,
    ErrorBlock,
    ResponseBlock,
    TextBlock,
    serialize_blocks,
)

def test_serialize_blocks_single():
    blocks: list[ResponseBlock] = [
        TextBlock(content="Hello world")
    ]
    data = serialize_blocks(blocks)
    assert len(data) == 1
    assert data[0]["type"] == "text"
    assert data[0]["content"] == "Hello world"

def test_serialize_blocks_multiple():
    blocks: list[ResponseBlock] = [
        TextBlock(content="Here are the top candidates:"),
        CandidateCardBlock(
            candidate_id="123",
            application_id="456",
            name="Rahul",
            core_met=5,
            core_total=5,
        ),
        ErrorBlock(message="Something failed", recoverable=True)
    ]
    data = serialize_blocks(blocks)
    assert len(data) == 3
    assert data[0]["type"] == "text"
    assert data[1]["type"] == "candidate_card"
    assert data[1]["name"] == "Rahul"
    assert data[2]["type"] == "error"
    assert data[2]["recoverable"] is True

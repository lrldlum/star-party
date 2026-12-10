import numpy as np
import pytest

from app.engine.party_accumulator import PartyAccumulator


def test_master_matches_from_scratch_after_add_replace_and_remove():
    rng = np.random.default_rng(42)
    frames = rng.random((4, 3, 5), dtype=np.float32)
    weights = rng.random(frames.shape, dtype=np.float32)
    accumulator = PartyAccumulator(frames.shape[1:])

    def assert_master(indices):
        expected = np.average(
            frames[indices].astype(np.float64),
            weights=weights[indices].astype(np.float64),
            axis=0,
        )
        master = accumulator.master("L")
        assert master.dtype == np.float32
        np.testing.assert_allclose(master, expected, rtol=5 * np.finfo(np.float32).eps)

    accumulator.add("alice", "L", frames[0], weights[0])
    accumulator.add("bob", "L", frames[1], weights[1])
    accumulator.add("alice", "L", frames[2], weights[2])
    accumulator.add("alice", "R", frames[0], weights[0])
    assert_master([0, 1, 2])
    np.testing.assert_array_equal(accumulator.coverage("L"), np.full((3, 5), 2))

    replacement = frames[3] * weights[3]
    for _ in range(2):
        accumulator.replace("alice", "L", replacement, weights[3])
    assert_master([1, 3])

    accumulator.remove("alice", "L")
    accumulator.remove("alice", "L")
    assert_master([1])
    np.testing.assert_array_equal(accumulator.coverage("L"), np.ones((3, 5)))
    np.testing.assert_allclose(accumulator.master("R"), frames[0], rtol=1e-7)


def test_empty_and_zero_weight_pixels():
    accumulator = PartyAccumulator((2, 2))
    np.testing.assert_array_equal(accumulator.master("L"), np.zeros((2, 2)))
    np.testing.assert_array_equal(accumulator.coverage("L"), np.zeros((2, 2)))

    accumulator.add("alice", "L", [[2, np.nan], [8, 10]], [[1, 0], [0, 3]])
    accumulator.add("bob", "L", [[6, 4], [9, 12]], [[1, 2], [0, 0]])
    np.testing.assert_array_equal(accumulator.master("L"), [[4, 4], [0, 10]])
    np.testing.assert_array_equal(accumulator.coverage("L"), [[2, 1], [0, 1]])

    accumulator.remove("alice", "L")
    accumulator.remove("bob", "L")
    np.testing.assert_array_equal(accumulator.master("L"), np.zeros((2, 2)))
    np.testing.assert_array_equal(accumulator.coverage("L"), np.zeros((2, 2)))


@pytest.mark.parametrize("operation", ["add", "replace"])
@pytest.mark.parametrize("shapes", [((2, 2), (2, 1)), ((2, 1), (2, 1)), ((2, 1), (2, 2))])
def test_shape_mismatch_raises(operation, shapes):
    accumulator = PartyAccumulator((2, 2))
    accumulator.add("alice", "L", np.ones((2, 2)), np.ones((2, 2)))
    with pytest.raises(ValueError, match="grid shape"):
        getattr(accumulator, operation)("alice", "L", np.zeros(shapes[0]), np.zeros(shapes[1]))
    np.testing.assert_array_equal(accumulator.master("L"), np.ones((2, 2)))

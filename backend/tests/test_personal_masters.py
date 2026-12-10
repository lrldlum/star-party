import numpy as np
import pytest

from app.engine.integrate import IntegrationParams, integrate
from app.engine.personal_masters import (
    PersonalMasterSub,
    build_personal_master,
    personal_master_key,
    personal_master_path,
)


def test_personal_master_key_and_path(tmp_path):
    selection = ("member-1", "rig-2", "Ha")
    key = "masters/member/member-1/rig-2/Ha"
    assert personal_master_key(*selection) == key

    path = personal_master_path(tmp_path, *selection)
    assert path == tmp_path / key
    assert not path.exists()
    assert personal_master_path(tmp_path, *selection, create=True) == path
    assert path.is_dir()
    assert personal_master_path(tmp_path, *selection, create=True) == path


@pytest.mark.parametrize("selection", [("../other", "rig", "Ha"), ("m", "a/b", "Ha"), ("m", "rig", "")])
def test_personal_master_key_rejects_invalid_components(selection):
    with pytest.raises(ValueError, match="single path component"):
        personal_master_key(*selection)


def test_personal_master_isolates_member_rig_and_filter(monkeypatch):
    monkeypatch.setenv("STACK_BACKEND", "cpu")
    subs = [
        PersonalMasterSub("m1", "r1", "Ha", np.full((2, 2), 2)),
        PersonalMasterSub("m1", "r2", "Ha", np.full((2, 2), 30)),
        PersonalMasterSub("m1", "r1", "OIII", np.full((2, 2), 60)),
        PersonalMasterSub("m2", "r1", "Ha", np.full((2, 2), 90)),
    ]
    for sub in subs:
        result = build_personal_master(subs, sub.member_id, sub.rig_id, sub.filter_name)
        assert result is not None
        np.testing.assert_array_equal(result.image, sub.frame)
        np.testing.assert_array_equal(result.coverage, np.ones((2, 2)))


def test_personal_master_matches_direct_integration(monkeypatch):
    monkeypatch.setenv("STACK_BACKEND", "cpu")
    frames = [
        np.array([[1, 2], [3, np.nan]], dtype=np.float32),
        np.array([[2, 3], [4, 5]], dtype=np.float32),
        np.array([[3, 60], [5, 6]], dtype=np.float32),
    ]
    weights = [1.0, 2.0, 4.0]
    params = IntegrationParams(rejection="sigma", kappa_high=2.0)
    subs = (PersonalMasterSub("m1", "r1", "Ha", frame, weight) for frame, weight in zip(frames, weights))

    result = build_personal_master(subs, "m1", "r1", "Ha", params)
    expected = integrate(frames, weights, params)

    assert result is not None
    np.testing.assert_array_equal(result.image, expected.image)
    np.testing.assert_array_equal(result.coverage, expected.coverage)
    assert result.weights == expected.weights
    assert result.rejected_fraction == expected.rejected_fraction
    assert result.params == expected.params


def test_personal_master_without_matching_subs():
    assert build_personal_master([], "m1", "r1", "Ha") is None
    sub = PersonalMasterSub("m1", "r2", "Ha", np.ones((2, 2)))
    assert build_personal_master([sub], "m1", "r1", "Ha") is None

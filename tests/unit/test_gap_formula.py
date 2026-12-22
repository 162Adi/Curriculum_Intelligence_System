import pytest
from app.agents.scoring import calculate_gap


@pytest.mark.parametrize('importance,coverage,score,severity', [
    (.9, 0, .9, 'CRITICAL'), (.8, .25, .6, 'HIGH'), (.5, .4, .3, 'MEDIUM'),
    (.4, .8, .08, 'LOW'), (1, 1, 0, 'LOW'), (0, .5, 0, 'LOW'),
    (.7, 0, .7, 'CRITICAL'), (.45, 0, .45, 'HIGH'), (.25, 0, .25, 'MEDIUM'),
])
def test_score(importance, coverage, score, severity):
    assert calculate_gap(importance, coverage) == {'score': score, 'severity': severity}


@pytest.mark.parametrize('importance,coverage', [(90, .2), (-1, 0), (.8, 1.1), (float('nan'), .5)])
def test_invalid_inputs(importance, coverage):
    with pytest.raises(ValueError):
        calculate_gap(importance, coverage)

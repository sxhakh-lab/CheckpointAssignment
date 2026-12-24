import pytest

from app.dal.entities import EnvironmentState
from app.errors import StorageUnavailable
from app.evaluation_cache import EvaluationCache


class FakeRepository:
    def __init__(self):
        self.flags = {"a": "ON", "b": "OFF"}
        self.regions = []
        self.reads = 0
        self.down = False
        self.during_read = lambda: None

    def get_environments(self, env, keys):
        self.reads += 1
        if self.down:
            raise StorageUnavailable()
        result = {key: EnvironmentState(status=self.flags[key], regions=tuple(self.regions))
                  for key in keys if key in self.flags}
        self.during_read()
        return result

    def get_environment(self, key, env):
        return self.get_environments(env, [key]).get(key)


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def repo():
    return FakeRepository()


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def cache(repo, clock):
    return EvaluationCache(repo, ttl=5, clock=clock)


def status(cache, key="a", env="prod"):
    state = cache.get_many(env, [key])[key]
    return state and state.status


def test_change_is_visible_after_ttl(cache, repo, clock):
    assert status(cache) == "ON"
    repo.flags["a"] = "OFF"
    clock.now += 4.9
    assert status(cache) == "ON"
    assert repo.reads == 1
    clock.now += 0.1
    assert status(cache) == "OFF"


def test_not_found_is_cached(cache, repo):
    assert status(cache, "x") is None
    assert status(cache, "x") is None
    assert repo.reads == 1


def test_regions_are_cached_with_the_state(cache, repo):
    repo.regions = ["eu"]
    assert cache.get_many("prod", ["a"])["a"].regions == {"eu"}
    assert cache.get_many("prod", ["a"])["a"].regions == {"eu"}
    assert repo.reads == 1


def test_environments_are_separate(cache, repo):
    status(cache, env="dev")
    status(cache, env="prod")
    assert repo.reads == 2


def test_bulk_reads_only_missing_keys(cache, repo):
    status(cache, "a")
    states = cache.get_many("prod", ["a", "b", "x"])
    assert (states["a"].status, states["b"].status, states["x"]) == ("ON", "OFF", None)
    cache.get_many("prod", ["a", "b", "x"])
    assert repo.reads == 2


def test_outage_serves_last_known_value_for_five_minutes(cache, repo, clock):
    status(cache)
    repo.down = True
    clock.now += 10
    assert status(cache) == "ON"
    assert status(cache) == "ON"
    assert repo.reads == 2  # the failed read is not repeated on every request
    clock.now += 280
    assert status(cache) == "ON"
    clock.now += 11
    with pytest.raises(StorageUnavailable):
        status(cache)
    repo.down = False
    assert status(cache) == "ON"


def test_outage_without_cached_value(cache, repo):
    status(cache, "a")
    repo.down = True
    with pytest.raises(StorageUnavailable):
        cache.get_many("prod", ["a", "b"])


def test_slow_read_does_not_replace_newer_result(cache, repo, clock):
    def change_and_read_again():
        repo.during_read = lambda: None
        repo.flags["a"] = "OFF"
        clock.now += 1
        assert status(cache) == "OFF"

    repo.during_read = change_and_read_again
    assert status(cache) == "ON"
    assert status(cache) == "OFF"


def test_zero_ttl_disables_cache(repo, clock):
    cache = EvaluationCache(repo, ttl=0, clock=clock)
    status(cache)
    status(cache)
    assert repo.reads == 2


def test_size_is_bounded(repo, clock):
    cache = EvaluationCache(repo, ttl=5, clock=clock, max_entries=2)
    for key in ("a", "b", "x"):
        status(cache, key)
    status(cache, "x")
    assert repo.reads == 3
    status(cache, "a")
    assert repo.reads == 4


def test_only_one_reader_refreshes_an_expired_entry(cache, repo, clock):
    def read_from_another_thread():
        repo.during_read = lambda: None
        assert status(cache) == "ON"  # the old value, without a second read
        assert repo.reads == 2

    status(cache)
    clock.now += 5
    repo.flags["a"] = "OFF"
    repo.during_read = read_from_another_thread
    assert status(cache) == "OFF"


def test_long_expired_entry_is_not_used_during_a_refresh(cache, repo, clock):
    def read_from_another_thread():
        repo.during_read = lambda: None
        assert status(cache) == "OFF"

    status(cache)
    clock.now += 60
    repo.flags["a"] = "OFF"
    repo.during_read = read_from_another_thread
    assert status(cache) == "OFF"

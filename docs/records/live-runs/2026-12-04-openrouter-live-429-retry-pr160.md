# Live check: openrouter-live-429-retry-pr160

Runs of one command, recorded at the time. They differ only in when they ran and how they exited.

## Run 0 (`2026-12-04-openrouter-live-429-retry-pr160-run0.md`)

- Date: 2026-12-04T19:41:04Z
- Commit: 036b7c1
- Command: `sh -c 'cd backend && PYTHONPATH=src TRACEX_TEST_OPENROUTER_API_KEY="$(cat <KEY_FILE>)" TRACEX_TEST_ALLOW_NO_ZDR=1 TRACEX_TEST_OPENROUTER_MODEL='"'"'nvidia/nemotron-3-ultra-550b-a55b:free'"'"' TRACEX_TEST_OPENROUTER_UPSTREAM='"'"'Nvidia'"'"' /tmp/venv312/bin/python -m pytest tests/test_model_gateway_live.py -k '"'"'openrouter or the_wait'"'"' -v -rs -p no:cacheprovider'`
- Exit code: 1
- Duration: 8.9 s

## Output

```
============================= test session starts ==============================
platform linux -- Python 3.12.16, pytest-9.2.0, pluggy-1.7.0 -- /tmp/venv312/bin/python
rootdir: /tmp/tracex/backend
configfile: pyproject.toml
plugins: timeout-2.4.0, asyncio-1.5.0, platformdirs-4.14.9, anyio-4.16.0
timeout: 120.0s
timeout method: signal
timeout func_only: False
asyncio: mode=Mode.STRICT, debug=False, asyncio_default_fixture_loop_scope=None, asyncio_default_test_loop_scope=function
collecting ... collected 13 items / 9 deselected / 4 selected

tests/test_model_gateway_live.py::test_live_credential_verification[openrouter] PASSED [ 25%]
tests/test_model_gateway_live.py::test_live_generation_is_bounded_and_recorded[openrouter] PASSED [ 50%]
tests/test_model_gateway_live.py::test_live_duplicate_request_is_refused_without_a_second_call[openrouter] FAILED [ 75%]
tests/test_model_gateway_live.py::test_the_wait_ends_on_a_real_answer_and_gives_up_at_the_deadline PASSED [100%]

=================================== FAILURES ===================================
___ test_live_duplicate_request_is_refused_without_a_second_call[openrouter] ___

provider = 'openrouter'

    @pytest.mark.parametrize("provider", sorted(KEY_ENV))
    def test_live_duplicate_request_is_refused_without_a_second_call(provider: str) -> None:
        key = _key(provider)
        model_gateway, connection, budget, request_id, first, _records = _call_that_waits_out_a_rate_limit(provider, key)
        second = asyncio.run(model_gateway.generate(connection, _prompt(provider), budget, request_id))
>       assert first.status == "completed", first.error
E       AssertionError: GatewayError(code='malformed_response', message='The provider returned an invalid response.', retryable=False)
E       assert 'error' == 'completed'
E         
E         - completed
E         + error

tests/test_model_gateway_live.py:171: AssertionError
================== 1 failed, 3 passed, 9 deselected in 7.40s ===================
/tmp/venv312/lib/python3.12/site-packages/pytest_asyncio/plugin.py:306: PytestDeprecationWarning: The configuration option "asyncio_default_fixture_loop_scope" is unset.
The event loop scope for asynchronous fixtures will default to the fixture scope. Future versions of pytest-asyncio will default the loop scope for asynchronous fixtures to "function" scope. Set the default fixture loop scope explicitly in order to avoid unexpected behavior in the future. Valid fixture loop scopes are: "function", "class", "module", "package", "session". Set it to "fixture-scope" to keep the current behavior.

  warnings.warn(PytestDeprecationWarning(_DEFAULT_FIXTURE_LOOP_SCOPE_UNSET))
```

## Run 1 (`2026-12-04-openrouter-live-429-retry-pr160-run1.md`)

- Date: 2026-12-04T19:41:19Z
- Commit: 036b7c1
- Command: `sh -c 'cd backend && PYTHONPATH=src TRACEX_TEST_OPENROUTER_API_KEY="$(cat <KEY_FILE>)" TRACEX_TEST_ALLOW_NO_ZDR=1 TRACEX_TEST_OPENROUTER_MODEL='"'"'nvidia/nemotron-3-ultra-550b-a55b:free'"'"' TRACEX_TEST_OPENROUTER_UPSTREAM='"'"'Nvidia'"'"' /tmp/venv312/bin/python -m pytest tests/test_model_gateway_live.py -k '"'"'openrouter or the_wait'"'"' -v -rs -p no:cacheprovider'`
- Exit code: 1
- Duration: 10.0 s

## Output

```
============================= test session starts ==============================
platform linux -- Python 3.12.16, pytest-9.2.0, pluggy-1.7.0 -- /tmp/venv312/bin/python
rootdir: /tmp/tracex/backend
configfile: pyproject.toml
plugins: timeout-2.4.0, asyncio-1.5.0, platformdirs-4.14.9, anyio-4.16.0
timeout: 120.0s
timeout method: signal
timeout func_only: False
asyncio: mode=Mode.STRICT, debug=False, asyncio_default_fixture_loop_scope=None, asyncio_default_test_loop_scope=function
collecting ... collected 13 items / 9 deselected / 4 selected

tests/test_model_gateway_live.py::test_live_credential_verification[openrouter] PASSED [ 25%]
tests/test_model_gateway_live.py::test_live_generation_is_bounded_and_recorded[openrouter] FAILED [ 50%]
tests/test_model_gateway_live.py::test_live_duplicate_request_is_refused_without_a_second_call[openrouter] PASSED [ 75%]
tests/test_model_gateway_live.py::test_the_wait_ends_on_a_real_answer_and_gives_up_at_the_deadline PASSED [100%]

=================================== FAILURES ===================================
___________ test_live_generation_is_bounded_and_recorded[openrouter] ___________

provider = 'openrouter'

    @pytest.mark.parametrize("provider", sorted(KEY_ENV))
    def test_live_generation_is_bounded_and_recorded(provider: str) -> None:
        key = _key(provider)
        _model_gateway, _connection, budget, request_id, result, records = _call_that_waits_out_a_rate_limit(provider, key)
        assert key not in result.model_dump_json()
>       assert result.status == "completed", f"{provider} generation returned {result.status}: {result.error}"
E       AssertionError: openrouter generation returned error: code='malformed_response' message='The provider returned an invalid response.' retryable=False
E       assert 'error' == 'completed'
E         
E         - completed
E         + error

tests/test_model_gateway_live.py:157: AssertionError
================== 1 failed, 3 passed, 9 deselected in 8.61s ===================
/tmp/venv312/lib/python3.12/site-packages/pytest_asyncio/plugin.py:306: PytestDeprecationWarning: The configuration option "asyncio_default_fixture_loop_scope" is unset.
The event loop scope for asynchronous fixtures will default to the fixture scope. Future versions of pytest-asyncio will default the loop scope for asynchronous fixtures to "function" scope. Set the default fixture loop scope explicitly in order to avoid unexpected behavior in the future. Valid fixture loop scopes are: "function", "class", "module", "package", "session". Set it to "fixture-scope" to keep the current behavior.

  warnings.warn(PytestDeprecationWarning(_DEFAULT_FIXTURE_LOOP_SCOPE_UNSET))
```

## Run 2 (`2026-12-04-openrouter-live-429-retry-pr160-run2.md`)

- Date: 2026-12-04T19:41:24Z
- Commit: 036b7c1
- Command: `sh -c 'cd backend && PYTHONPATH=src TRACEX_TEST_OPENROUTER_API_KEY="$(cat <KEY_FILE>)" TRACEX_TEST_ALLOW_NO_ZDR=1 TRACEX_TEST_OPENROUTER_MODEL='"'"'nvidia/nemotron-3-ultra-550b-a55b:free'"'"' TRACEX_TEST_OPENROUTER_UPSTREAM='"'"'Nvidia'"'"' /tmp/venv312/bin/python -m pytest tests/test_model_gateway_live.py -k '"'"'openrouter or the_wait'"'"' -v -rs -p no:cacheprovider'`
- Exit code: 0
- Duration: 4.6 s

## Output

```
============================= test session starts ==============================
platform linux -- Python 3.12.16, pytest-9.2.0, pluggy-1.7.0 -- /tmp/venv312/bin/python
rootdir: /tmp/tracex/backend
configfile: pyproject.toml
plugins: timeout-2.4.0, asyncio-1.5.0, platformdirs-4.14.9, anyio-4.16.0
timeout: 120.0s
timeout method: signal
timeout func_only: False
asyncio: mode=Mode.STRICT, debug=False, asyncio_default_fixture_loop_scope=None, asyncio_default_test_loop_scope=function
collecting ... collected 13 items / 9 deselected / 4 selected

tests/test_model_gateway_live.py::test_live_credential_verification[openrouter] PASSED [ 25%]
tests/test_model_gateway_live.py::test_live_generation_is_bounded_and_recorded[openrouter] PASSED [ 50%]
tests/test_model_gateway_live.py::test_live_duplicate_request_is_refused_without_a_second_call[openrouter] PASSED [ 75%]
tests/test_model_gateway_live.py::test_the_wait_ends_on_a_real_answer_and_gives_up_at_the_deadline PASSED [100%]

======================= 4 passed, 9 deselected in 3.31s ========================
/tmp/venv312/lib/python3.12/site-packages/pytest_asyncio/plugin.py:306: PytestDeprecationWarning: The configuration option "asyncio_default_fixture_loop_scope" is unset.
The event loop scope for asynchronous fixtures will default to the fixture scope. Future versions of pytest-asyncio will default the loop scope for asynchronous fixtures to "function" scope. Set the default fixture loop scope explicitly in order to avoid unexpected behavior in the future. Valid fixture loop scopes are: "function", "class", "module", "package", "session". Set it to "fixture-scope" to keep the current behavior.

  warnings.warn(PytestDeprecationWarning(_DEFAULT_FIXTURE_LOOP_SCOPE_UNSET))
```

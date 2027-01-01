#!/usr/bin/env bash
# test_demo_model.sh — which model demo.sh runs the workers with
# [opensrm-s6f4m].
#
# demo.sh used to name an Anthropic model of its own, and went on naming it
# after it was retired. With an Anthropic key it now names none, so the
# workers use nthlayer-common's default. This sources demo/demo.sh (which
# dispatches only when run) and calls detect_llm_model in a shell per case.
# No Docker, no network, no model call.

set -euo pipefail

TEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRONTDOOR="$(cd "$TEST_DIR/.." && pwd)"

pass_count=0
fail_count=0

# check <name> <expected "model|stub"> [VAR=value...]: "unset" is a variable
# the workers' process would not see.
check() {
    local name="$1" expected="$2" got
    shift 2
    got="$(env -u NTHLAYER_MODEL -u NTHLAYER_LLM_STUB -u ANTHROPIC_API_KEY -u OPENAI_API_KEY "$@" \
        bash -c '
            source "$1" > /dev/null
            detect_llm_model > /dev/null 2>&1
            # A child process, as the workers are: only what was exported.
            bash -c "echo \"\${NTHLAYER_MODEL-unset}|\${NTHLAYER_LLM_STUB-unset}\""
        ' _ "$FRONTDOOR/demo/demo.sh")"
    if [[ "$got" == "$expected" ]]; then
        echo "  PASS: $name"
        pass_count=$((pass_count + 1))
    else
        echo "  FAIL: $name: got '$got', expected '$expected'" >&2
        fail_count=$((fail_count + 1))
    fi
}

check "no model and no key: the canned stub" "unset|canned"
check "an Anthropic key: nthlayer-common's default" "unset|unset" ANTHROPIC_API_KEY=k
check "an OpenAI key: an OpenAI model" "openai/gpt-4o|unset" OPENAI_API_KEY=k
check "both keys: Anthropic" "unset|unset" ANTHROPIC_API_KEY=k OPENAI_API_KEY=k
check "a named model wins over the Anthropic key" "p/m|unset" NTHLAYER_MODEL=p/m ANTHROPIC_API_KEY=k
check "a named model wins over the OpenAI key" "p/m|unset" NTHLAYER_MODEL=p/m OPENAI_API_KEY=k
check "a named model needs no key" "p/m|unset" NTHLAYER_MODEL=p/m
check "an empty model is no name: the OpenAI key decides" "openai/gpt-4o|unset" NTHLAYER_MODEL= OPENAI_API_KEY=k
check "an empty model and an Anthropic key: nthlayer-common's default" "|unset" NTHLAYER_MODEL= ANTHROPIC_API_KEY=k
check "an empty model and no key: the canned stub" "|canned" NTHLAYER_MODEL=

echo "$pass_count passed, $fail_count failed"
[[ "$fail_count" -eq 0 ]]

import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Live, Nudge, PromptRead } from '../types'

// Patterns ported from scripts/analyze.py; keep them in step.
const VERIFY_RE =
  /\b(test|tests|pytest|jest|vitest|mocha|rspec|go test|cargo (test|build|check|clippy)|npm (run )?(test|build|lint|typecheck)|pnpm|yarn (test|build|lint)|tsc|eslint|ruff|mypy|make\b|cmake --build|msbuild|dotnet (build|test)|gradle|mvn|xcodebuild|UnrealBuildTool|RunUAT|Build\.(bat|sh)|unity.*-runTests|ctest|flake8|lint)\b/i
const SPECIFIC_RE =
  /(`[^`]+`|[\w.-]+\/[\w./-]+|\b\w+\.(py|ts|tsx|js|jsx|cs|cpp|h|hpp|go|rs|rb|java|kt|swift|md|json|yaml|yml|toml|uasset|uproject|ini|sql|sh)\b|\b[a-z]+_[a-z_]+\b|\b[a-z]+[A-Z]\w+\b|\b[A-Z][a-z]+[A-Z]\w+\b|Traceback|Error:|Exception|line \d+|https?:\/\/)/
const CRITERIA_RE =
  /\b(should|must|so that|expected|expect|done when|acceptance|without breaking|make sure|ensure|verify|constraint|don't touch|do not (change|touch|modify))\b/i
const CORRECTION_RE =
  /^\s*(no\b|nope|wrong|that'?s not|that is not|not what i|revert|undo|stop\b|why did you|you (broke|deleted|removed|changed)|still (broken|failing|not|wrong)|(it )?(doesn'?t|didn'?t|does not|did not) work|try again|actually,? (no|that)|this is wrong|that broke)/i
const EDIT_TOOLS = new Set(['Edit', 'Write', 'MultiEdit', 'NotebookEdit'])

const LOOP_AT = 3
const UNVERIFIED_AT = 5

const PANE = 'coach-live'
const EMPTY: Live = {
  prompts: 0,
  corrections: 0,
  streak: 0,
  edits: 0,
  unverified: 0,
  verifyRuns: 0,
  last: null,
}
// Bump the tag when Live's fields change: it declines what an older version stored.
const live = atom({ plugin: 'coach', key: 'live' } as const, EMPTY, {
  shape: 'live-1',
})
const nudge = atom({ plugin: 'coach', key: 'nudge' } as const, null)
const dismissed = atom({ plugin: 'coach', key: 'dismissed' } as const, [])

export function readPrompt(text: string): PromptRead {
  const words = text.trim().split(/\s+/).filter(Boolean).length
  const isSpecific = SPECIFIC_RE.test(text)

  return {
    words,
    isSpecific,
    hasCriteria: CRITERIA_RE.test(text),
    isVague: words < 12 && !isSpecific,
  }
}

async function raise($: EngineInterface, next: Nudge) {
  const gone = await read($, dismissed)
  const now = await read($, nudge)
  if (gone.includes(next.id) || now?.id === next.id) {
    return
  }
  await update($, nudge, () => next)
  $.ui.toast(next.text)
}

async function clear($: EngineInterface, prefix: string) {
  await update($, nudge, n => (n?.id.startsWith(prefix) ? null : n))
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: 'coach-live',
      description: 'Open the live Coach pane',
    })
    void $.ui.open({ id: PANE, title: 'Coach' })

    return next(e)
  })

  on('command.run', { command: 'coach-live' }, async $ => {
    await $.ui.open({ id: PANE, title: 'Coach' })

    return { text: 'Coach pane opened.' }
  })

  on('prompt.submit', async ($, e, next) => {
    if (e.isMeta || e.command) {
      return next(e)
    }
    const isCorrection = CORRECTION_RE.test(e.text)
    const state = await update($, live, s => ({
      ...s,
      prompts: s.prompts + 1,
      corrections: s.corrections + (isCorrection ? 1 : 0),
      streak: isCorrection ? s.streak + 1 : 0,
      last: readPrompt(e.text),
    }))

    if (state.streak >= LOOP_AT) {
      await raise($, {
        id: `loop@${state.corrections - state.streak}`,
        text: `${state.streak} corrections in a row. Try restating the constraint, or what "done" looks like.`,
      })
    } else if (state.streak === 0) {
      await clear($, 'loop@')
    }

    return next(e)
  })

  on('tool.call', async ($, e, next) => {
    // Count the main conversation only, not subagents' own calls.
    if (e.agentId) {
      return next(e)
    }
    if (EDIT_TOOLS.has(e.tool)) {
      await update($, live, s => ({
        ...s,
        edits: s.edits + 1,
        unverified: s.unverified + 1,
      }))
    } else if (e.tool === 'Bash' && VERIFY_RE.test(String(e.command ?? ''))) {
      await update($, live, s => ({
        ...s,
        verifyRuns: s.verifyRuns + 1,
        unverified: 0,
      }))
      await clear($, 'verify@')
    }

    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    const s = await read($, live)
    if (s.unverified >= UNVERIFIED_AT) {
      await raise($, {
        id: `verify@${s.verifyRuns}`,
        text: `${s.unverified} edits since the last test or build. Ask Claude to prove it works.`,
      })
    }

    return next(e)
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const n = await read($, nudge)
    if (n === null || e.props.hasSurvey) {
      return next(e)
    }
    const { Box, Button, Text } = $.ui.resolve(e)

    return (
      <Box>
        <Text color="warning">Coach: </Text>
        <Text>{n.text} </Text>
        <Button
          key="dismiss"
          label="Dismiss"
          onPress={async () => {
            await update($, dismissed, d => [...d, n.id])
            await update($, nudge, () => null)
          }}
        />
      </Box>
    )
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text } = $.ui.resolve(e)
    const s = await read($, live)
    const n = await read($, nudge)
    const rate = s.prompts === 0 ? 0 : Math.round((s.corrections / s.prompts) * 100)
    const last = s.last

    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="column">
          <Text bold>Course correction</Text>
          <Text color={s.streak >= LOOP_AT ? 'error' : s.streak > 0 ? 'warning' : 'success'}>
            {s.streak === 0 ? 'No correction loop' : `${s.streak} in a row`}
          </Text>
          <Text dimColor>
            {s.corrections} of {s.prompts} prompts were corrections ({rate}%)
          </Text>
        </Box>
        <Box flexDirection="column">
          <Text bold>Verification</Text>
          <Text
            color={
              s.unverified >= UNVERIFIED_AT ? 'error' : s.unverified > 0 ? 'warning' : 'success'
            }
          >
            {s.unverified === 0
              ? s.edits === 0
                ? 'No edits yet'
                : 'All edits verified'
              : `${s.unverified} edits not yet verified`}
          </Text>
          <Text dimColor>
            {s.edits} edits, {s.verifyRuns} test/build runs
          </Text>
        </Box>
        <Box flexDirection="column">
          <Text bold>Last prompt</Text>
          {last === null ? (
            <Text dimColor>Nothing yet.</Text>
          ) : (
            <Box flexDirection="column">
              <Text color={last.isVague ? 'warning' : 'success'}>
                {last.isVague ? 'Vague' : 'Specific enough'} ({last.words} words)
              </Text>
              <Text dimColor>
                {last.isSpecific ? 'names files/code' : 'no files or code named'},{' '}
                {last.hasCriteria ? 'states done-criteria' : 'no done-criteria'}
              </Text>
            </Box>
          )}
        </Box>
        {n !== null && (
          <Box flexDirection="column">
            <Text bold>Nudge</Text>
            <Text color="warning">{n.text}</Text>
          </Box>
        )}
      </Box>
    )
  })
}

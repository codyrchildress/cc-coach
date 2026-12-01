import { expect, test } from 'claude-code/testing'

const pane = (surface: 'terminal' | 'desktop') =>
  ({
    plugin: 'coach',
    surface,
    component: 'Pane',
    requestId: 'coach-live',
    props: {
      title: 'Coach',
      isFocused: false,
      bodyColumns: 40,
      placement: 'dock',
      scroll: { offset: 0, bodyRows: 30 },
      view: {},
    },
  }) as const

const band = (surface: 'terminal' | 'desktop') =>
  ({
    plugin: 'coach',
    surface,
    component: 'AbovePrompt',
    props: {
      hasSurvey: false,
      isCollapsed: false,
      isWorking: false,
      maxRows: 3,
      bodyColumns: 80,
      scroll: { offset: 0, bodyRows: 3 },
      view: {},
    },
  }) as const

test('three corrections in a row raise a nudge, Dismiss clears it', async ($, on) => {
  on('command.register', () => ({ value: { command: 'coach-live' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('prompt.submit', (_, e) => ({ text: e.text }))

  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.prompt.submit({ text: 'Fix the crash in src/app.ts so that login works', wait: true, origin: { kind: 'composer' } })
  await $.prompt.submit({ text: "no, that's not it", wait: true, origin: { kind: 'composer' } })
  await $.prompt.submit({ text: 'still broken', wait: true, origin: { kind: 'composer' } })
  await $.prompt.submit({ text: "it doesn't work", wait: true, origin: { kind: 'composer' } })

  for (const surface of ['terminal', 'desktop'] as const) {
    const p = await $.ui.mount(pane(surface))
    expect((await p.find({ type: 'Text', text: /in a row/ }))?.text).toBe('3 in a row')
    await p.unmount()
  }

  const ui = await $.ui.mount(band('desktop'))
  expect((await ui.find({ type: 'Text', text: /corrections in a row/ }))?.text).toContain('3 corrections')
  await ui.press({ key: 'dismiss' })
  expect(await ui.find({ type: 'Text', text: /corrections in a row/ })).toBeUndefined()
  await ui.unmount()
})

test('edits without a test run show, and a test run clears them', async ($, on) => {
  on('command.register', () => ({ value: { command: 'coach-live' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('tool.call', () => ({ result: {} }))

  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.tool.call({ tool: 'Edit', file_path: '/a.ts', old_string: 'a', new_string: 'b' })
  await $.tool.call({ tool: 'Edit', file_path: '/a.ts', old_string: 'b', new_string: 'c' })

  let ui = await $.ui.mount(pane('desktop'))
  expect((await ui.find({ type: 'Text', text: /not yet verified/ }))?.text).toBe('2 edits not yet verified')
  await ui.unmount()

  await $.tool.call({ tool: 'Bash', command: 'npm test' })
  ui = await $.ui.mount(pane('desktop'))
  expect((await ui.find({ type: 'Text', text: /verified/ }))?.text).toBe('All edits verified')
  await ui.unmount()
})

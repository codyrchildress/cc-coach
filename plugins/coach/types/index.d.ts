export type PromptRead = {
  words: number
  isSpecific: boolean
  hasCriteria: boolean
  isVague: boolean
}

export type Live = {
  prompts: number
  corrections: number
  /** Corrections in a row, reset by any prompt that is not one. */
  streak: number
  edits: number
  /** Edits since the last test/build/lint run. */
  unverified: number
  verifyRuns: number
  last: PromptRead | null
}

export type Nudge = { id: string; text: string }

declare module 'claude-code' {
  interface PluginState {
    coach: {
      live: Shaped<Live>
      nudge: Nudge | null
      /** Nudge ids the person dismissed this session. */
      dismissed: string[]
    }
  }
}

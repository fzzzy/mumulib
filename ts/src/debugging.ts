// Whether debugging is on, as set by state.debug(). The state and dialog
// modules both check it. index.ts doesn't export it.

let on = false

function set_debugging(mode: boolean) {
  on = mode
}

function debugging(): boolean {
  return on
}

// Log to the console, but only while debugging is on.
function log(...args: unknown[]) {
  if (on) {
    console.log(...args)
  }
}

export { set_debugging, debugging, log }

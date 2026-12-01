// Types for the parts of domino that src/dom.ts uses. domino has no types.
declare module 'domino' {
  const domino: {
    createWindow(html?: string, address?: string): Window & typeof globalThis
  }
  export default domino
}

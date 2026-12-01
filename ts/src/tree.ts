// The state tree. Only the state and dialog modules use it, and index.ts
// doesn't export it. Pages get the state from onstate as it changes, not by
// reading the tree directly.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export const tree: { [key: string]: any } = {}

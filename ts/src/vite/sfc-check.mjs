#!/usr/bin/env node
/**
 * Type checks .sfc.html components. tsc can't see them, and Vite only strips
 * their types. Each component is turned, in memory, into the module the
 * plugin makes of it. TypeScript checks those modules with the project's
 * tsconfig, and their imports resolve from disk as usual. Because the script
 * is copied verbatim, each error is reported at its line and column in the
 * .sfc.html.
 *
 * The files the tsconfig names are checked too, in the same program, and an
 * import of a .sfc.html in any of them resolves to the component's module.
 * So importing a component gives its own class, with its own properties.
 * tsc alone only knows sfc-client's `declare module '*.sfc.html'`, which is
 * just some custom element. Run this instead of tsc, not as well as tsc.
 *
 *     mumulib-sfc-check [--project tsconfig.json] [--declarations] [dir or file ...]
 *
 * With --declarations, it also writes each component's declarations next to
 * it, as <name>.sfc.html.d.ts, so tsc and editors know its class too.
 *
 * With no paths, it checks every .sfc.html under the working directory. It
 * prints errors the way tsc does, and exits with status 1 if there are any.
 *
 * This file is plain JavaScript typed with JSDoc, so it ships as it is.
 */
import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { parseSfc } from './sfc.mjs'

const SKIP = new Set(['node_modules', 'dist', 'coverage-frontend', 'var'])

/**
 * Return the absolute path of every .sfc.html in or under `paths`.
 *
 * @param {string[]} paths
 * @returns {string[]}
 */
export function findSfcFiles(paths) {
  /** @type {string[]} */
  const found = []
  /** @param {string} at */
  const walk = (at) => {
    const stat = fs.statSync(at)
    if (stat.isFile()) {
      if (at.endsWith('.sfc.html')) found.push(path.resolve(at))
      return
    }
    for (const entry of fs.readdirSync(at, { withFileTypes: true })) {
      if (entry.name.startsWith('.') || SKIP.has(entry.name)) continue
      walk(path.join(at, entry.name))
    }
  }
  for (const at of paths) walk(at)
  return found.sort()
}

/**
 * @typedef {object} SfcError
 * @property {string} file The .sfc.html file.
 * @property {number} line The line, counting from 1.
 * @property {number} column The column, counting from 1.
 * @property {number} code The TypeScript error number.
 * @property {string} message
 */

/**
 * Return the type errors in `files`, placed in the .sfc.html they belong to.
 *
 * @param {string[]} files Absolute paths of .sfc.html files.
 * @param {{ project?: string, sources?: boolean }} [options] The tsconfig,
 *   found from the working directory if not given, and whether to also check
 *   the files it names, not only the components.

 * @returns {Promise<SfcError[]>}
 */
export async function checkSfc(files, options = {}) {
  const { ts, program, modules, sources } = await buildProgram(files, options, {
    noEmit: true,
  })
  const reported = new Set(sources)
  /** @type {SfcError[]} */
  const errors = []
  for (const diagnostic of ts.getPreEmitDiagnostics(program)) {
    // Report a project file's error where it is, as tsc would.
    if (diagnostic.file && reported.has(diagnostic.file.fileName)) {
      const where = diagnostic.file.getLineAndCharacterOfPosition(
        diagnostic.start ?? 0,
      )
      errors.push({
        file: diagnostic.file.fileName,
        line: where.line + 1,
        column: where.character + 1,
        code: diagnostic.code,
        message: ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n'),
      })
      continue
    }
    const module = diagnostic.file && modules.get(diagnostic.file.fileName)
    if (!module) continue
    // After the generated header, the module is the script verbatim, so an
    // offset in one is the same offset in the other.
    const headerLength = module.code.length - (module.script?.length ?? 0)
    const offset = diagnostic.start ?? 0
    const at =
      module.script && offset >= headerLength
        ? module.script.start + offset - headerLength
        : 0
    const before = module.source.slice(0, at).split('\n')
    errors.push({
      file: module.file,
      line: before.length,
      column: before[before.length - 1].length + 1,
      code: diagnostic.code,
      message: ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n'),
    })
  }
  return errors
}

/**
 * Write declarations for each component in `files`, next to it, as
 * `<name>.sfc.html.d.ts`. TypeScript reads that file for
 * `import ... from './<name>.sfc.html'`, without any settings, before
 * sfc-client's wildcard. So tsc and editors know a component's own class
 * too. The files are generated from the component, so don't edit or commit
 * them.
 *
 * @param {string[]} files Absolute paths of .sfc.html files.
 * @param {{ project?: string }} [options] The tsconfig, as for checkSfc.
 * @returns {Promise<string[]>} The declaration files written.
 */
export async function writeDeclarations(files, options = {}) {
  const { program, modules } = await buildProgram(files, options, {
    noEmit: false,
    declaration: true,
    emitDeclarationOnly: true,
    noEmitOnError: false,
  })
  /** @type {string[]} */
  const written = []
  for (const [name, module] of modules) {
    if (!files.includes(module.file)) continue
    const source = program.getSourceFile(name)
    if (!source) continue
    program.emit(source, (_out, text) => {
      const target = `${module.file}.d.ts`
      const header = `// Generated by mumulib-sfc-check from ${path.basename(module.file)}; do not edit.\n`
      fs.writeFileSync(target, header + text)
      written.push(target)
    })
  }
  return written
}

/**
 * Build the program that checkSfc and writeDeclarations share. It holds the
 * components as the plugin makes them, and the tsconfig's own files if
 * asked for. Imports of a .sfc.html resolve to its component.
 *
 * @param {string[]} files
 * @param {{ project?: string, sources?: boolean }} options
 * @param {import('typescript').CompilerOptions} overrides
 */
async function buildProgram(files, options, overrides) {
  const ts = (await import('typescript')).default
  const configPath =
    options.project ?? ts.findConfigFile(process.cwd(), ts.sys.fileExists)

  /** @type {import('typescript').CompilerOptions} */
  let compilerOptions = {
    strict: true,
    target: ts.ScriptTarget.ES2022,
    module: ts.ModuleKind.ESNext,
    moduleResolution: ts.ModuleResolutionKind.Bundler,
    skipLibCheck: true,
  }
  // Include the project's declarations too, such as its vite/client and
  // sfc-client, but only report errors in the components.
  /** @type {string[]} */
  let declarations = []
  // The project's own files, checked and reported along with the components.
  /** @type {string[]} */
  let sources = []
  if (configPath) {
    const read = ts.readConfigFile(configPath, ts.sys.readFile)
    const parsed = ts.parseJsonConfigFileContent(
      read.config,
      ts.sys,
      path.dirname(configPath),
    )
    compilerOptions = parsed.options
    declarations = parsed.fileNames.filter((name) => name.endsWith('.d.ts'))
    sources = options.sources
      ? parsed.fileNames.filter((name) => !name.endsWith('.d.ts'))
      : []
  }
  compilerOptions = { ...compilerOptions, ...overrides }

  /** @type {Map<string, { file: string, source: string, code: string, script: { start: number, length: number, lines: number } | null }>} */
  const modules = new Map()
  /** Return the module a .sfc.html becomes, making it the first time. @param {string} file */
  const moduleFor = (file) => {
    const name = `${file}.ts`
    if (!modules.has(name)) {
      const source = fs.readFileSync(file, 'utf-8')
      const { code, script } = parseSfc(source, file)
      modules.set(name, { file, source, code, script })
    }
    return name
  }
  for (const file of files) moduleFor(file)

  const host = ts.createCompilerHost(compilerOptions)
  const { getSourceFile, fileExists, readFile } = host
  host.fileExists = (name) => modules.has(name) || fileExists.call(host, name)
  host.readFile = (name) => modules.get(name)?.code ?? readFile.call(host, name)
  host.getSourceFile = (name, languageVersion, ...rest) => {
    const module = modules.get(name)
    return module
      ? ts.createSourceFile(name, module.code, languageVersion, true)
      : getSourceFile.call(host, name, languageVersion, ...rest)
  }
  // Resolve an import of a .sfc.html to its component's module, as the
  // plugin makes it, not to the wildcard declaration. Other imports resolve
  // as usual.
  host.resolveModuleNameLiterals = (literals, containing, redirected, opts) =>
    literals.map((literal) => {
      const specifier = literal.text
      if (specifier.endsWith('.sfc.html') && specifier.startsWith('.')) {
        const file = path.resolve(path.dirname(containing), specifier)
        if (fs.existsSync(file)) {
          return {
            resolvedModule: {
              resolvedFileName: moduleFor(file),
              extension: ts.Extension.Ts,
              isExternalLibraryImport: false,
            },
          }
        }
      }
      return ts.resolveModuleName(
        specifier,
        containing,
        opts,
        host,
        undefined,
        redirected,
      )
    })

  const program = ts.createProgram(
    [...modules.keys(), ...sources, ...declarations],
    compilerOptions,
    host,
  )
  return { ts, program, modules, sources }
}

/** @param {string[]} argv */
async function main(argv) {
  /** @type {string | undefined} */
  let project
  let declarations = false
  /** @type {string[]} */
  const paths = []
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--project' || argv[i] === '-p') project = argv[++i]
    else if (argv[i] === '--declarations') declarations = true
    else paths.push(argv[i])
  }
  const files = findSfcFiles(paths.length ? paths : ['.'])
  // With a tsconfig given, its own files are checked too. When it's found by
  // searching from the working directory, only the components are checked.
  const errors = await checkSfc(files, {
    project,
    sources: project !== undefined,
  })
  for (const e of errors) {
    const where = path.relative(process.cwd(), e.file)
    console.log(
      `${where}:${e.line}:${e.column} - error TS${e.code}: ${e.message}`,
    )
  }
  const s = files.length === 1 ? '' : 's'
  const where = project ? ` and ${path.basename(project)}'s files` : ''
  console.log(
    errors.length
      ? `${errors.length} error${errors.length === 1 ? '' : 's'} in ${files.length} component${s}${where}.`
      : `${files.length} component${s}${where}, no type errs.`,
  )
  if (declarations) {
    const written = await writeDeclarations(files, { project })
    const n = written.length
    console.log(
      `Wrote ${n} declaration${n === 1 ? '' : 's'}, <name>.sfc.html.d.ts.`,
    )
  }
  process.exitCode = errors.length ? 1 : 0
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(fs.realpathSync(process.argv[1])).href
) {
  await main(process.argv.slice(2))
}

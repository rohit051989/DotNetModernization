// The npm pack's code analyzer: finds React code-level signals with the TypeScript compiler API.
//
//   node analyze.mjs <repository folder>
//
// Parse only: it builds each file's syntax tree and reads it. It does not type check, load a tsconfig, run any project
// code or touch the network, so the same files always give the same output. Prints one JSON document on stdout.
// Read-only against the repository. The `typescript` package is the pack's only dependency (package.json).
import { createRequire } from 'node:module'
import fs from 'node:fs'
import path from 'node:path'

// `require`, not `import`, so the package resolves from this folder's node_modules or from NODE_PATH.
const require = createRequire(import.meta.url)
const ts = require('typescript')

// 1.2.0: `modules`, one entry per file: what it imports and mocks, its test suites and tests, and how many members with
// logic it declares (the test hook, techstacks/npm/tests.py).
// 1.5.0: HTTP clients by table (HTTP_CLIENTS): a call is a verb method (get, post, del...) or a call of the client itself, and
//   the receiver must resolve, by its import or require, to a known client: axios, redaxios, superagent (also through
//   superagent-promise), got, ky, request, needle, node-fetch and its kin, ofetch, jQuery's ajax, and XMLHttpRequest.open.
//   A `get` on anything else (a Map, a store) is never a call.
// 1.4.0: calls made with superagent (`superagent.get(url)`, `.del`, `.put`, `.post`, and `superagent('GET', url)`), also through
//   the `superagent-promise` wrapper (`superagentPromise(_superagent, Promise)`): library 'superagent'.
// 1.3.0: a module's `computed_loads`: import() and require() calls whose path is not a string literal, which no analysis can
// follow (the impact hook, techstacks/npm/impact.py, names them as a known limit).
// 1.6.0: one walk of each file's syntax tree instead of three; a URL in a template literal without substitutions is
//   collected too; `satisfies` is unwrapped when reading a URL; the fields nothing reads are no longer written
//   (files_scanned, the line range of a mock and a test, a test's depth, the end line of a suite and an import). The
//   output is printed without indentation.
// 1.7.0: a wrapper of the file's own (`requests.get = url => superagent.get(ROOT + url)`, or `get(url)`) is followed: each call
//   of it (`requests.get('/user')`) is one call with the argument put in the URL, and the wrapper's own generic call is
//   dropped when at least one call of it is read. Within one file only; a wrapper imported from another file stays generic.
const ANALYZER_VERSION = '1.7.0'
const SKIP_DIRS = new Set(['.git', 'node_modules', 'dist', 'build', 'out', 'coverage', '.next', '.turbo', '.cache'])
const EXTENSIONS = new Set(['.js', '.jsx', '.ts', '.tsx', '.mjs', '.cjs'])
const LEGACY_LIFECYCLE = new Set([
  'componentWillMount', 'componentWillReceiveProps', 'componentWillUpdate',
  'UNSAFE_componentWillMount', 'UNSAFE_componentWillReceiveProps', 'UNSAFE_componentWillUpdate',
])
const COMPONENT_BASES = new Set(['Component', 'PureComponent'])
const HTTP_VERBS = new Set(['get', 'post', 'put', 'patch', 'delete', 'head', 'options'])
// The HTTP clients the analyzer knows, by module. `style` says how a call is written:
//   axios     axios.get(url), axios(url), axios({ url, method }), axios.request(config); create({ baseURL })
//   verbs     client.get(url) and the other verbs (del for delete), client(url, { method }), client('GET', url), client({ url });
//             create or extend({ baseURL | prefixUrl })
//   fetch     client(url, { method }): the fetch function under another name
//   jquery    $.ajax(settings), $.ajax(url, settings), $.get(url), $.post(url), $.getJSON(url)
const HTTP_CLIENTS = new Map([
  ['axios', { library: 'axios', style: 'axios' }],
  ['redaxios', { library: 'redaxios', style: 'axios' }],
  ['superagent', { library: 'superagent', style: 'verbs' }],
  ['got', { library: 'got', style: 'verbs' }],
  ['ky', { library: 'ky', style: 'verbs' }],
  ['ky-universal', { library: 'ky', style: 'verbs' }],
  ['request', { library: 'request', style: 'verbs' }],
  ['needle', { library: 'needle', style: 'verbs' }],
  ['node-fetch', { library: 'node-fetch', style: 'fetch' }],
  ['cross-fetch', { library: 'cross-fetch', style: 'fetch' }],
  ['isomorphic-fetch', { library: 'isomorphic-fetch', style: 'fetch' }],
  ['isomorphic-unfetch', { library: 'unfetch', style: 'fetch' }],
  ['unfetch', { library: 'unfetch', style: 'fetch' }],
  ['ofetch', { library: 'ofetch', style: 'fetch' }],
  ['jquery', { library: 'jquery', style: 'jquery' }],
])
const CLIENT_WRAPPERS = new Set(['superagent-promise']) // wrapper(client, Promise) is the client again
// Test runners' globals (Jest, Vitest, Mocha, Jasmine, Cypress; Playwright's `test`): a call to one, named by a string, is
// a test or a suite. Hooks and helpers on the same objects are neither.
const TEST_ROOTS = new Set(['it', 'test', 'specify', 'xit', 'fit'])
const SUITE_ROOTS = new Set(['describe', 'context', 'suite', 'xdescribe', 'fdescribe'])
const NOT_A_TEST = new Set(['beforeEach', 'afterEach', 'beforeAll', 'afterAll', 'before', 'after', 'use', 'step', 'extend',
  'setTimeout', 'info', 'fixme', 'slow', 'fail', 'expect', 'configure'])
const URL_LITERAL = /^https?:\/\/[^\s'"]+$/i

function listSourceFiles(root) {
  const found = []
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      if (entry.isDirectory()) {
        if (!SKIP_DIRS.has(entry.name.toLowerCase())) walk(path.join(dir, entry.name))
      } else if (EXTENSIONS.has(path.extname(entry.name).toLowerCase()) && !entry.name.endsWith('.d.ts')) {
        found.push(path.join(dir, entry.name))
      }
    }
  }
  walk(root)
  return found.sort()
}

function scriptKind(file) {
  const ext = path.extname(file).toLowerCase()
  if (ext === '.ts') return ts.ScriptKind.TS
  if (ext === '.tsx') return ts.ScriptKind.TSX
  return ts.ScriptKind.JSX // .js files in a React app carry JSX too
}

// A string literal or a template literal without substitutions: its text.
function stringValue(node) {
  return node && ts.isStringLiteralLike(node) ? node.text : null
}

// An expression without the parentheses, type assertions (`as`, `satisfies`) and non-null marks around it.
const unwrap = (node) => {
  while (node && (ts.isParenthesizedExpression(node) || ts.isAsExpression(node) || ts.isNonNullExpression(node)
                  || ts.isSatisfiesExpression(node))) node = node.expression
  return node
}

// What an expression says about a URL: its text where it is known from the file alone, and how much of it is. A string,
// a constant of the same file and a template or concatenation of them give the URL; a part that is not known stays in
// the text as {name} and makes it partial; anything else is unresolved.
function describeUrl(expression, constants, depth = 0) {
  const node = unwrap(expression)
  if (!node || depth > 6) return { text: null, resolution: 'unresolved', placeholder: 'dynamic' }
  const literal = stringValue(node)
  if (literal !== null) return { text: literal, resolution: 'resolved' }
  if (ts.isIdentifier(node)) {
    return constants.has(node.text)
      ? { text: constants.get(node.text), resolution: 'resolved' }
      : { text: `{${node.text}}`, resolution: 'unresolved', placeholder: node.text }
  }
  const parts = []
  if (ts.isTemplateExpression(node)) {
    parts.push({ text: node.head.text, resolution: 'resolved' })
    for (const span of node.templateSpans) {
      parts.push(describeUrl(span.expression, constants, depth + 1), { text: span.literal.text, resolution: 'resolved' })
    }
  } else if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.PlusToken) {
    parts.push(describeUrl(node.left, constants, depth + 1), describeUrl(node.right, constants, depth + 1))
  } else {
    return { text: null, resolution: 'unresolved', placeholder: 'dynamic' }
  }
  const known = parts.filter((part) => part.resolution === 'resolved').length
  const text = parts.map((part) => part.text ?? '{dynamic}').join('')
  const missing = parts.find((part) => part.resolution !== 'resolved')
  if (known === 0) return { text, resolution: 'unresolved', placeholder: missing?.placeholder ?? 'dynamic' }
  return { text, resolution: known === parts.length ? 'resolved' : 'partial', placeholder: missing?.placeholder }
}

function propertyOf(objectNode, name) {
  if (!objectNode || !ts.isObjectLiteralExpression(objectNode)) return undefined
  for (const property of objectNode.properties) {
    if (ts.isPropertyAssignment(property) && ts.isIdentifier(property.name) && property.name.text === name) return property.initializer
    if (ts.isShorthandPropertyAssignment(property) && property.name.text === name) return property.name
  }
  return undefined
}

// A function whose body is more than nothing: an expression body, or a block with at least one statement.
function hasBody(fn) {
  if (!fn || !fn.body) return false
  return !ts.isBlock(fn.body) || fn.body.statements.length > 0
}

const isFunctionNode = (node) => !!node && (ts.isArrowFunction(node) || ts.isFunctionExpression(node))

// How many members with logic a value declares: a function, a class's methods, an object's functions, or a function
// handed to a wrapper (`React.memo(() => …)`, `connect(…)(Component)`).
function logicIn(value) {
  const node = unwrap(value)
  if (!node) return 0
  if (isFunctionNode(node)) return hasBody(node) ? 1 : 0
  if (ts.isClassExpression(node)) return logicInClass(node)
  if (ts.isObjectLiteralExpression(node)) {
    let count = 0
    for (const property of node.properties) {
      if (ts.isMethodDeclaration(property) || ts.isGetAccessorDeclaration(property) || ts.isSetAccessorDeclaration(property)) {
        if (hasBody(property)) count += 1
      } else if (ts.isPropertyAssignment(property) && isFunctionNode(unwrap(property.initializer))) {
        if (hasBody(unwrap(property.initializer))) count += 1
      }
    }
    return count
  }
  if (ts.isCallExpression(node)) {
    return node.arguments.reduce((sum, argument) => sum + (isFunctionNode(unwrap(argument)) || ts.isClassExpression(unwrap(argument))
      ? logicIn(argument) : 0), 0) + (ts.isCallExpression(node.expression) ? logicIn(node.expression) : 0)
  }
  return 0
}

function logicInClass(classNode) {
  let count = 0
  for (const member of classNode.members) {
    if (ts.isMethodDeclaration(member) || ts.isConstructorDeclaration(member) || ts.isGetAccessorDeclaration(member)
        || ts.isSetAccessorDeclaration(member)) {
      if (hasBody(member)) count += 1
    } else if (ts.isPropertyDeclaration(member) && isFunctionNode(unwrap(member.initializer))) {
      if (hasBody(unwrap(member.initializer))) count += 1
    }
  }
  return count
}

// The names a test-runner call is made through: `it`, `test.only`, `test.each([...])`, `test.describe.parallel` give the
// global first, then each property.
function calleeChain(callee) {
  const names = []
  let node = callee
  while (node) {
    if (ts.isIdentifier(node)) {
      names.unshift(node.text)
      return names
    }
    if (ts.isPropertyAccessExpression(node)) {
      names.unshift(node.name.text)
      node = node.expression
    } else if (ts.isCallExpression(node)) {
      node = node.expression
    } else if (ts.isTaggedTemplateExpression(node)) {
      node = node.tag
    } else {
      return null
    }
  }
  return null
}

function testNameOf(node) {
  if (!node) return null
  const literal = stringValue(node)
  if (literal !== null) return literal
  if (ts.isTemplateExpression(node)) return node.head.text + node.templateSpans.map((s) => `{…}${s.literal.text}`).join('')
  return null
}

// How many members with logic a file declares: top-level functions, classes' methods, exported objects' functions.
function logicMembers(source) {
  let logic = 0
  for (const statement of source.statements) {
    if (ts.isFunctionDeclaration(statement)) {
      if (hasBody(statement)) logic += 1
    } else if (ts.isClassDeclaration(statement)) {
      logic += logicInClass(statement)
    } else if (ts.isVariableStatement(statement)) {
      for (const declaration of statement.declarationList.declarations) logic += logicIn(declaration.initializer)
    } else if (ts.isExportAssignment(statement)) {
      logic += logicIn(statement.expression)
    } else if (ts.isExpressionStatement(statement)) {
      // module.exports = …, exports.name = …
      const expression = unwrap(statement.expression)
      if (ts.isBinaryExpression(expression) && expression.operatorToken.kind === ts.SyntaxKind.EqualsToken) {
        logic += logicIn(expression.right)
      }
    }
  }
  return logic
}

// One file as a module, read node by node during the file's one walk: what it imports (import, export … from, require,
// import()), what it mocks (jest.mock and vi.mock replace a module, so a test that mocks a file is not testing it), its
// test suites and tests, and the http(s) URLs it writes. `read(node, depth)` returns the suite depth of the node's
// children; `done(relative, logic)` the module.
function moduleReader(lineOf) {
  const imports = []
  const mocks = []
  const suites = []
  const tests = []
  const computedLoads = []
  const urls = new Set()

  const read = (node, depth) => {
    if ((ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) && node.moduleSpecifier) {
      const specifier = stringValue(node.moduleSpecifier)
      if (specifier !== null) imports.push({ specifier, kind: ts.isImportDeclaration(node) ? 'import' : 'export', line_start: lineOf(node) })
    }
    if (ts.isStringLiteralLike(node) && URL_LITERAL.test(node.text)) urls.add(node.text)
    if (!ts.isCallExpression(node)) return depth
    const first = node.arguments[0]
    const specifier = stringValue(first)
    const isImport = node.expression.kind === ts.SyntaxKind.ImportKeyword
    const isRequire = ts.isIdentifier(node.expression) && node.expression.text === 'require'
    if ((isImport || isRequire) && first && specifier === null) {
      computedLoads.push({ kind: isImport ? 'dynamic' : 'require', line_start: lineOf(node) })
    }
    if (isImport && specifier !== null) {
      imports.push({ specifier, kind: 'dynamic', line_start: lineOf(node) })
    } else if (isRequire && specifier !== null) {
      imports.push({ specifier, kind: 'require', line_start: lineOf(node) })
    } else if (ts.isPropertyAccessExpression(node.expression) && ['mock', 'doMock'].includes(node.expression.name.text)
               && ts.isIdentifier(node.expression.expression) && ['jest', 'vi'].includes(node.expression.expression.text)
               && specifier !== null) {
      mocks.push({ specifier })
    } else {
      const chain = calleeChain(node.expression)
      const name = testNameOf(first)
      if (chain && name !== null && !chain.slice(1).some((part) => NOT_A_TEST.has(part))) {
        const [root, ...rest] = chain
        if (SUITE_ROOTS.has(root) || (TEST_ROOTS.has(root) && rest.includes('describe'))) {
          suites.push({ name, depth, line_start: lineOf(node) })
          return depth + 1
        }
        if (TEST_ROOTS.has(root)) tests.push({ name })
      }
    }
    return depth
  }
  const done = (relative, logic) => ({ source_path: relative, imports, mocks, suites, tests, logic_members: logic,
    urls: [...urls].sort(), computed_loads: computedLoads })
  return { read, done }
}

function analyzeFile(file, relative) {
  const text = fs.readFileSync(file, 'utf-8').replace(/^﻿/, '')
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, scriptKind(file))
  const signals = []
  const calls = [] // HTTP calls: fetch and the clients of HTTP_CLIENTS
  const reactNamespaces = new Set() // local names bound to the whole 'react' module
  const reactNamed = new Map() // local name -> imported name, from 'react'
  const clients = new Map() // local name -> {library, style} of an imported or required HTTP client
  const clientWrappers = new Set() // local names bound to a wrapper function (superagent-promise)
  const instances = new Map() // local name -> {library, style, base}: a client made with create() or extend()
  const xhrNames = new Set() // local names of `new XMLHttpRequest()`
  const constants = new Map() // local string constants of this file
  const createStoreNames = new Set() // local names of createStore imported from 'redux'

  const lineOf = (node) => source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1
  const at = (node) => ({ line_start: lineOf(node), line_end: source.getLineAndCharacterOfPosition(node.getEnd()).line + 1 })
  const add = (name, node, value) => signals.push({ signal_name: name, source_path: relative, value, ...at(node) })

  // Imports first: what 'React', 'Component' and 'createStore' are bound to decides what the rest means.
  for (const statement of source.statements) {
    if (!ts.isImportDeclaration(statement)) continue
    const moduleName = stringValue(statement.moduleSpecifier)
    const clause = statement.importClause
    if (moduleName === 'enzyme') add('REACT_ENZYME_IMPORT', statement, 'enzyme')
    if (!clause) continue
    const known = HTTP_CLIENTS.get(moduleName)
    if (known) {
      if (clause.name) clients.set(clause.name.text, known)
      const bound = clause.namedBindings
      if (bound && ts.isNamespaceImport(bound)) clients.set(bound.name.text, known)
      if (bound && ts.isNamedImports(bound)) { // import { got } from 'got'
        for (const element of bound.elements) {
          if ((element.propertyName ?? element.name).text === moduleName) clients.set(element.name.text, known)
        }
      }
    }
    if (CLIENT_WRAPPERS.has(moduleName) && clause.name) clientWrappers.add(clause.name.text)
    if (moduleName === 'react') {
      if (clause.name) reactNamespaces.add(clause.name.text)
      const bindings = clause.namedBindings
      if (bindings && ts.isNamespaceImport(bindings)) reactNamespaces.add(bindings.name.text)
      if (bindings && ts.isNamedImports(bindings)) {
        for (const element of bindings.elements) {
          reactNamed.set(element.name.text, (element.propertyName ?? element.name).text)
        }
      }
    }
    if (moduleName === 'redux' && clause.namedBindings && ts.isNamedImports(clause.namedBindings)) {
      for (const element of clause.namedBindings.elements) {
        if ((element.propertyName ?? element.name).text === 'createStore') createStoreNames.add(element.name.text)
      }
    }
  }


  // Constants and axios clients first, so a call above the line that declares its client still resolves.
  const collect = (node) => {
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer) {
      const literal = stringValue(node.initializer)
      if (literal !== null) constants.set(node.name.text, literal)
      const init = node.initializer
      const requiredClient = (call) => ts.isCallExpression(call) && ts.isIdentifier(call.expression) && call.expression.text === 'require'
        ? HTTP_CLIENTS.get(stringValue(call.arguments[0]) ?? '') : undefined
      if (ts.isCallExpression(init)) {
        const callee = init.expression
        const own = requiredClient(init) // const axios = require('axios')
        if (own) clients.set(node.name.text, own)
        // superagentPromise(_superagent, Promise) gives the client back.
        if (ts.isIdentifier(callee) && clientWrappers.has(callee.text) && init.arguments[0] && ts.isIdentifier(init.arguments[0])
            && clients.has(init.arguments[0].text)) {
          clients.set(node.name.text, clients.get(init.arguments[0].text))
        }
        // axios.create({ baseURL }), got.extend({ prefixUrl }), ky.create({ prefixUrl }).
        if (ts.isPropertyAccessExpression(callee) && ['create', 'extend'].includes(callee.name.text) && ts.isIdentifier(callee.expression)
            && clients.has(callee.expression.text)) {
          const base = propertyOf(init.arguments[0], 'baseURL') ?? propertyOf(init.arguments[0], 'prefixUrl')
          instances.set(node.name.text, { ...clients.get(callee.expression.text), base: base ? describeUrl(base, constants) : null })
        }
      }
      // const got = require('got').default
      if (ts.isPropertyAccessExpression(init) && requiredClient(init.expression)) clients.set(node.name.text, requiredClient(init.expression))
      if (ts.isNewExpression(init) && ts.isIdentifier(init.expression) && init.expression.text === 'XMLHttpRequest') {
        xhrNames.add(node.name.text)
      }
    }
    ts.forEachChild(node, collect)
  }
  collect(source)

  const joined = (base, url) => {
    if (!base || base.text === null) return url
    if (url.text === null) return { ...url, text: base.text }
    const text = `${base.text.replace(/\/+$/, '')}/${url.text.replace(/^\/+/, '')}`
    const resolution = [base, url].every((x) => x.resolution === 'resolved') ? 'resolved' : 'partial'
    return { text, resolution, placeholder: url.placeholder ?? base.placeholder }
  }
  const wrappers = new Map() // key ('requests.get', 'get') -> {param index, name, calls: [the wrapper's own generic calls]}
  const candidates = [] // calls of something that may be a wrapper: {key, node}
  // The wrapper a node sits in: the nearest function, when it is bound to a name or an object's member.
  const wrapperOf = (node) => {
    let fn = node.parent
    while (fn && !(ts.isArrowFunction(fn) || ts.isFunctionExpression(fn) || ts.isFunctionDeclaration(fn) || ts.isMethodDeclaration(fn))) fn = fn.parent
    if (!fn) return null
    let key = null
    const holder = fn.parent
    if (ts.isVariableDeclaration(holder) && ts.isIdentifier(holder.name)) key = holder.name.text
    else if (ts.isFunctionDeclaration(fn) && fn.name) key = fn.name.text
    else {
      const member = ts.isMethodDeclaration(fn) ? fn : holder
      const name = member && member.name && (ts.isIdentifier(member.name) || ts.isStringLiteral(member.name)) ? member.name.text : null
      const object = member && member.parent
      const owner = object && ts.isObjectLiteralExpression(object) && object.parent && ts.isVariableDeclaration(object.parent)
        && ts.isIdentifier(object.parent.name) ? object.parent.name.text : null
      if (name && owner && (ts.isPropertyAssignment(member) || ts.isMethodDeclaration(member))) key = `${owner}.${name}`
    }
    return key ? { key, fn } : null
  }
  const addCall = (library, verb, url, node) => {
    const call = {
      library, verb: verb.toUpperCase(), url: url.text, resolution: url.resolution, placeholder: url.placeholder ?? null,
      source_path: relative, ...at(node),
    }
    calls.push(call)
    const holder = url.placeholder && url.placeholder !== 'dynamic' ? wrapperOf(node) : null // a URL built from a parameter
    const index = holder ? holder.fn.parameters.findIndex((x) => ts.isIdentifier(x.name) && x.name.text === url.placeholder) : -1
    if (index >= 0) {
      if (!wrappers.has(holder.key)) wrappers.set(holder.key, { index, name: url.placeholder, calls: [] })
      wrappers.get(holder.key).calls.push(call)
    }
  }
  const methodOf = (config) => {
    const method = propertyOf(config, 'method')
    return method ? (stringValue(method) ?? 'GET') : 'GET'
  }
  const readCall = (node) => {
    const callee = node.expression
    const first = node.arguments[0]
    if (ts.isIdentifier(callee)) candidates.push({ key: callee.text, node })
    else if (ts.isPropertyAccessExpression(callee) && ts.isIdentifier(callee.expression)) {
      candidates.push({ key: `${callee.expression.text}.${callee.name.text}`, node })
    }
    if ((ts.isIdentifier(callee) && callee.text === 'fetch')
        || (ts.isPropertyAccessExpression(callee) && callee.name.text === 'fetch' && ts.isIdentifier(callee.expression)
            && ['window', 'globalThis', 'self'].includes(callee.expression.text))) {
      if (first) addCall('fetch', methodOf(node.arguments[1]), describeUrl(first, constants), node)
      return
    }
    // A call on a known client (or on an instance made from one): the method name alone is never enough.
    const target = ts.isIdentifier(callee) ? callee : ts.isPropertyAccessExpression(callee) ? callee.expression : null
    if (!target || !ts.isIdentifier(target)) return
    if (ts.isPropertyAccessExpression(callee) && callee.name.text === 'open' && xhrNames.has(target.text)) {
      const verb = first ? stringValue(first) : null // xhr.open('GET', url)
      if (verb && node.arguments[1]) addCall('XMLHttpRequest', verb, describeUrl(node.arguments[1], constants), node)
      return
    }
    const instance = instances.get(target.text)
    const client = instance ?? clients.get(target.text)
    if (!client) return
    const base = instance?.base ?? null
    const url = (expression) => joined(base, describeUrl(expression, constants))
    if (client.style === 'jquery') {
      if (!ts.isPropertyAccessExpression(callee) || !first) return
      const name = callee.name.text
      if (name === 'get' || name === 'getJSON' || name === 'getScript') addCall(client.library, 'GET', url(first), node)
      else if (name === 'post') addCall(client.library, 'POST', url(first), node)
      else if (name === 'ajax') {
        const settings = ts.isObjectLiteralExpression(first) ? first : node.arguments[1]
        const type = settings ? (propertyOf(settings, 'type') ?? propertyOf(settings, 'method')) : null
        const where = ts.isObjectLiteralExpression(first) ? propertyOf(first, 'url') : first
        if (where) addCall(client.library, type ? (stringValue(type) ?? 'GET') : 'GET', url(where), node)
      }
      return
    }
    if (client.style === 'fetch') {
      if (ts.isIdentifier(callee) && first) addCall(client.library, methodOf(node.arguments[1]), url(first), node)
      return
    }
    if (ts.isPropertyAccessExpression(callee)) {
      const verb = callee.name.text === 'del' ? 'delete' : callee.name.text
      if (HTTP_VERBS.has(verb) && first) addCall(client.library, verb, url(first), node)
      else if (verb === 'request' && client.style === 'axios' && first) {
        const where = propertyOf(first, 'url')
        if (where) addCall(client.library, methodOf(first), url(where), node)
      }
      return
    }
    if (!first) return
    // The client called itself: axios(url) and axios({ url, method }); superagent('GET', url); got(url, { method }); request({ url }).
    if (ts.isObjectLiteralExpression(first)) {
      const where = propertyOf(first, 'url')
      if (where) addCall(client.library, methodOf(first), url(where), node)
    } else if (client.style === 'verbs' && node.arguments[1] && stringValue(first) !== null
               && HTTP_VERBS.has(stringValue(first).toLowerCase())) {
      addCall(client.library, stringValue(first), url(node.arguments[1]), node)
    } else {
      addCall(client.library, client.style === 'axios' ? 'GET' : methodOf(node.arguments[1]), url(first), node)
    }
  }

  const extendsReactComponent = (classNode) => {
    for (const heritage of classNode.heritageClauses ?? []) {
      if (heritage.token !== ts.SyntaxKind.ExtendsKeyword) continue
      for (const type of heritage.types) {
        const expression = type.expression
        if (ts.isPropertyAccessExpression(expression) && ts.isIdentifier(expression.expression)
            && reactNamespaces.has(expression.expression.text) && COMPONENT_BASES.has(expression.name.text)) return true
        if (ts.isIdentifier(expression) && COMPONENT_BASES.has(reactNamed.get(expression.text) ?? '')) return true
      }
    }
    return false
  }

  // The file's one walk: React signals and HTTP calls, and the module's imports, mocks, suites and tests.
  const reader = moduleReader(lineOf)
  const visit = (node, depth) => {
    if ((ts.isClassDeclaration(node) || ts.isClassExpression(node)) && extendsReactComponent(node)) {
      add('REACT_CLASS_COMPONENT', node, node.name ? node.name.text : '(anonymous)')
      for (const member of node.members) {
        const name = member.name && ts.isIdentifier(member.name) ? member.name.text : null
        if (name && LEGACY_LIFECYCLE.has(name)) add('REACT_LEGACY_LIFECYCLE', member, name)
      }
    }
    if (ts.isCallExpression(node)) {
      readCall(node)
      const callee = node.expression
      if (ts.isIdentifier(callee) && createStoreNames.has(callee.text)) add('REACT_REDUX_CREATE_STORE', node, 'createStore')
      if (ts.isIdentifier(callee) && callee.text === 'require' && stringValue(node.arguments[0]) === 'enzyme') {
        add('REACT_ENZYME_IMPORT', node, 'enzyme')
      }
    }
    const inner = reader.read(node, depth)
    ts.forEachChild(node, (child) => visit(child, inner))
  }
  visit(source, 0)
  // Calls of the file's own wrappers: one call each, with the argument in the URL.
  const followed = new Set()
  for (const { key, node } of candidates) {
    const wrapper = wrappers.get(key)
    const argument = wrapper && node.arguments[wrapper.index]
    if (!argument) continue
    const given = describeUrl(argument, constants)
    for (const generic of wrapper.calls) {
      if (generic.line_start <= lineOf(node) && lineOf(node) <= generic.line_end) continue // the wrapper's own body
      const text = generic.url.replace(`{${wrapper.name}}`, given.text ?? '{dynamic}')
      const resolved = given.resolution === 'resolved' && !/\{[^}]*\}/.test(text)
      calls.push({ ...generic, url: text, resolution: resolved ? 'resolved' : 'partial',
                   placeholder: resolved ? null : (given.placeholder ?? 'dynamic'), ...at(node) })
      followed.add(generic)
    }
  }
  const kept = calls.filter((call) => !followed.has(call))
  return { signals, calls: kept, module: reader.done(relative, logicMembers(source)) }
}

const root = process.argv[2]
if (!root || !fs.statSync(root, { throwIfNoEntry: false })?.isDirectory()) {
  console.error('usage: node analyze.mjs <repository folder>')
  process.exit(2)
}
const absoluteRoot = path.resolve(root)
const files = listSourceFiles(absoluteRoot)
const signals = []
const calls = []
const modules = []
const failures = []
for (const file of files) {
  const relative = path.relative(absoluteRoot, file).split(path.sep).join('/')
  try {
    const found = analyzeFile(file, relative)
    signals.push(...found.signals)
    calls.push(...found.calls)
    modules.push(found.module)
  } catch (error) {
    failures.push({ source_path: relative, error: String(error.message ?? error) })
  }
}
const byPlace = (a, b) => (a.source_path < b.source_path ? -1 : a.source_path > b.source_path ? 1 : 0) || a.line_start - b.line_start
calls.sort((a, b) => byPlace(a, b) || (a.verb < b.verb ? -1 : a.verb > b.verb ? 1 : 0))
signals.sort((a, b) => (a.source_path < b.source_path ? -1 : a.source_path > b.source_path ? 1 : 0)
  || a.line_start - b.line_start || (a.signal_name < b.signal_name ? -1 : a.signal_name > b.signal_name ? 1 : 0))
process.stdout.write(JSON.stringify({
  analyzer_version: ANALYZER_VERSION, typescript_version: ts.version, signals, calls, modules, failures,
}) + '\n')

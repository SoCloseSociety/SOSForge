/** Local declaration for the two node builtins the CONTRACT test needs
 * (alertRules.contract.test.ts reads the generated table and the shared
 * fixture matrix off disk, from outside this package).
 *
 * The same reason as raw.d.ts beside it: the project does not depend on
 * `@types/node` and the tests must not change the build config to add one.
 * Declared narrowly, so this never becomes a back door for node APIs in
 * code that ships to a browser. */
declare module 'node:fs' {
  export function readFileSync(path: string, encoding: 'utf8'): string
  export function existsSync(path: string): boolean
}

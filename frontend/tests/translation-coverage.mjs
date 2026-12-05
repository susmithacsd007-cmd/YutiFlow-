import { readFileSync, readdirSync } from "node:fs";
import ts from "typescript";

const root = new URL("../src/", import.meta.url);
const messages = new Map();
const failures = [];
const fallback = new Map();
const slots = text => [...text.matchAll(/\{(\w+)\}/g)].map(match => match[1]).sort().join(",");
const properties = new Set(["label","placeholder","aria-label","title","description","hint"]);
const source = (path, url = root) => ts.createSourceFile(path, readFileSync(new URL(path, url), "utf8"), ts.ScriptTarget.Latest, true);
for (const path of ["locales/resources.ts", "locales/features.ts"]) {
  const ast = source(path);
  function visit(node) {
    if (ts.isPropertyAssignment(node) && ts.isStringLiteral(node.name) && ts.isArrayLiteralExpression(node.initializer)) {
      const key = node.name.text;
      const values = node.initializer.elements.map(value => ts.isStringLiteral(value) ? value.text : "");
      if (messages.has(key)) failures.push("Duplicate resource key: " + key);
      messages.set(key, values);
      if (values.length !== 6) failures.push(key + " does not have all six regional values");
      values.forEach((value, index) => {
        if (!value.trim() || slots(value) !== slots(key) || value === key) failures.push(key + " regional slot " + (index + 1) + " is empty, unchanged, or has different parameters");
      });
    }
    ts.forEachChild(node, visit);
  }
  visit(ast);
}
for (const dir of ["pages", "components"]) {
  for (const file of readdirSync(new URL(dir + "/", root)).filter(name => name.endsWith(".tsx"))) {
    const path = dir + "/" + file;
    const ast = source(path);
    function visit(node) {
      let text;
      if (ts.isJsxText(node)) text = node.getText(ast).trim().replace(/\s+/g, " ");
      if (ts.isJsxAttribute(node) && properties.has(node.name.getText(ast)) && node.initializer && ts.isStringLiteral(node.initializer)) text = node.initializer.text;
      if (ts.isCallExpression(node) && ["t", "tr"].includes(node.expression.getText(ast)) && node.arguments[0] && ts.isStringLiteral(node.arguments[0])) text = node.arguments[0].text;
      if (text && /[A-Za-z]{3}/.test(text) && !messages.has(text)) {
        const locations = fallback.get(text) ?? [];
        if (!locations.includes(path)) locations.push(path);
        fallback.set(text, locations);
      }
      ts.forEachChild(node, visit);
    }
    visit(ast);
  }
}
for (const failure of failures) console.error(failure);
console.log(messages.size + " resource keys checked; " + failures.length + " resource errors; " + fallback.size + " uncovered static candidates.");
if (process.argv.includes("--list")) for (const [text, paths] of fallback) console.log(paths.join(", ") + ": " + text);
if (failures.length || (process.argv.includes("--strict") && fallback.size)) process.exitCode = 1;

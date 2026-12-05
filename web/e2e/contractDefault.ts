/**
 * POL-10 — the smallest response the API contract allows, for a mocked route
 * no scenario answered. Answering `{}` everywhere let pages throw on a missing
 * list and still lay out, so the route audit passed over broken surfaces.
 *
 * Built from the generated OpenAPI document: arrays are empty, required object
 * properties are filled with their own minimal value, optional ones are left
 * out unless they carry a default (the server always sends those), nullable values are null and enums take their first member. A route the
 * contract does not describe still gets `{}`.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

type Schema = Record<string, unknown>;

const spec = JSON.parse(
  readFileSync(join(import.meta.dirname, "..", "src", "lib", "generated", "openapi.json"), "utf8"),
) as { paths: Record<string, Record<string, Schema>>; components: { schemas: Record<string, Schema> } };

const templates = Object.keys(spec.paths).map(template => ({
  template,
  pattern: new RegExp(`^${template.replace(/[.*+?^$()|[\]\\]/g, "\\$&").replace(/\{[^}]+\}/g, "[^/]+")}$`),
  literal: !template.includes("{"),
}));

function resolve(schema: Schema): Schema {
  const ref = schema.$ref;
  if (typeof ref === "string") return resolve(spec.components.schemas[ref.split("/").at(-1) ?? ""] ?? {});
  return schema;
}

function minimal(input: Schema, depth = 0): unknown {
  const schema = resolve(input);
  if (depth > 12) return null;
  if ("const" in schema) return schema.const;
  if (Array.isArray(schema.enum) && schema.enum.length) return schema.enum[0];
  for (const key of ["anyOf", "oneOf"] as const) {
    const options = schema[key];
    if (Array.isArray(options)) {
      if (options.some(option => resolve(option as Schema).type === "null")) return null;
      return minimal(options[0] as Schema, depth + 1);
    }
  }
  if (Array.isArray(schema.allOf) && schema.allOf.length) return minimal(schema.allOf[0] as Schema, depth + 1);
  if ("default" in schema) return schema.default;
  switch (schema.type) {
    case "array": return [];
    case "string": return "";
    case "integer":
    case "number": return 0;
    case "boolean": return false;
    case "null": return null;
    default: {
      const properties = (schema.properties ?? {}) as Record<string, Schema>;
      const required = (schema.required ?? []) as string[];
      // Required properties, plus those the server always serialises because
      // they carry a default.
      const sent = Object.keys(properties).filter(name => required.includes(name) || "default" in resolve(properties[name]));
      return Object.fromEntries(sent.map(name => [name, minimal(properties[name] ?? {}, depth + 1)]));
    }
  }
}

/** The minimal contract-valid body for `method path`, or `{}` when undescribed. */
export function contractDefault(method: string, path: string): unknown {
  const match = templates.find(entry => entry.literal && entry.pattern.test(path))
    ?? templates.find(entry => entry.pattern.test(path));
  const operation = match && spec.paths[match.template][method.toLowerCase()];
  const responses = (operation?.responses ?? {}) as Record<string, Schema>;
  const ok = responses["200"] ?? responses["201"];
  const schema = (ok?.content as Record<string, Schema> | undefined)?.["application/json"]?.schema as Schema | undefined;
  return schema ? minimal(schema) : {};
}

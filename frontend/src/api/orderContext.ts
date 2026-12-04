const orderReference = /^(?:DEMO|YF)-\d+$/;

export function displayOrderReference(text: string) {
  return text.replace(/\bDEMO-(?=\d+\b)/gi, "SAMPLE-");
}

export function findOrderReferences(text: string) {
  return (text.match(/\b(?:DEMO|SAMPLE|YF)-\d+\b/gi) ?? [])
    .map((reference) => reference.toUpperCase().replace(/^SAMPLE-/, "DEMO-"));
}

export function validOrderContext(value: string | null | undefined) {
  return value && orderReference.test(value) ? value : "";
}

export function withOrder(path: string, order: string) {
  const reference = validOrderContext(order);
  if (!reference) return path;
  const [pathname, query] = path.split("?");
  const params = new URLSearchParams(query);
  params.set("order", reference);
  return `${pathname}?${params}`;
}

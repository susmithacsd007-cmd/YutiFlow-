import { useEffect, useState } from "react";
import { request } from "../api/client";
import { workspaceApi, type Material } from "../api/workspace";
import { useLanguage } from "./Language";
import { Button, Field, State } from "./ui";
import WorkflowForm from "./WorkflowForm";

type Product = {id: number; name: string; archived_at: string | null};

export default function OrderRecipe({onPublished, onSaving}: {onPublished: () => void; onSaving: (saving: boolean) => void}) {
  const {t} = useLanguage();
  const [choices, setChoices] = useState<{products: Product[]; materials: Material[]}>();
  const [error, setError] = useState("");
  const [lines, setLines] = useState([{id: 0, material: ""}]);
  const [nextLine, setNextLine] = useState(1);
  useEffect(() => {
    let active = true;
    Promise.all([request<Product[]>("/catalog/products"), workspaceApi.materials()]).then(([products, materials]) => {
      if (active) setChoices({products: products.filter(item => !item.archived_at), materials: materials.filter(item => !item.archived_at)});
    }).catch((failure: Error) => {if (active) setError(failure.message);});
    return () => {active = false;};
  }, []);

  return <>
    {error && <State kind="error">{error}</State>}
    {!choices && !error && <State kind="loading">Loading products and inventory…</State>}
    {choices && (!choices.products.length || !choices.materials.length) && <p>{t("Add a product in your group details and add its ingredients to Inventory first.")}</p>}
    {choices && choices.products.length > 0 && choices.materials.length > 0 && <WorkflowForm label="Publish recipe" saved={onPublished} run={async (d, key) => {
      const fraction = (name: string) => (Number(d.get(name)) / 100).toFixed(6);
      const bom = lines.map(({id}) => {
        const material = choices.materials.find(row => row.id === Number(d.get(`material-${id}`)))!;
        return {material_id: material.id, quantity: d.get(`quantity-${id}`), unit: material.stock_unit,
          basis: "batch", waste_basis: "net", wastage: "0", unit_cost: d.get(`cost-${id}`)};
      });
      const recipe = {
        variant_name: d.get("variant"), finished_unit: d.get("unit"), batch_size: d.get("batch"),
        packaging: d.get("packaging"), variable_overhead: d.get("variable"), fixed_overhead: d.get("fixed"),
        pricing_method: "markup", target: fraction("markup"),
        planning: {planning_yield: fraction("yield"), first_pass_yield: fraction("yield"), rework_recovery: "0",
          rework_cost_per_failure: "0", delivery: d.get("delivery"), fee: fraction("fee"), work_mode: d.get("workMode")},
        bom, stages: [{name: "Production and packing", kind: "active", duration_basis: "per_batch", hours: d.get("hours"),
          required_skill: d.get("skill") || null, pay: {basis: "piece", rate: d.get("rate"), piece_basis: "starts"}}],
        quality: [{name: "Final inspection", rule: d.get("quality")}],
      };
      onSaving(true);
      try {
        await request(`/catalog/products/${d.get("product")}/recipes`, recipe, key);
      } finally {
        onSaving(false);
      }
    }}>
      <div className="form-grid">
        <label className="field">{t("Product")}<select name="product" required defaultValue=""><option value="" disabled>{t("Choose a product")}</option>
          {choices.products.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <Field label="Size or variant name" name="variant" required maxLength={120} placeholder="200 g jar"/>
        <Field label="Finished unit" name="unit" required maxLength={30} placeholder="jar"/>
        <Field label="Units started per batch" name="batch" required type="number" min="1" step="1"/>
        <Field label="Conservative saleable yield (%)" name="yield" required type="number" min="0.01" max="100" step="0.01"/>
        <Field label="Production hours per batch" name="hours" required type="number" min="0.01" step="0.01"/>
        <Field label="Proposed wage per unit started (₹)" name="rate" required type="number" min="0" step="0.01"/>
        <Field label="Required skill (optional)" name="skill" maxLength={120}/>
        <label className="field">{t("Work mode")}<select name="workMode" defaultValue="hybrid"><option value="hybrid">{t("Home or centre")}</option><option value="home">{t("Home")}</option><option value="centre">{t("Centre")}</option></select></label>
        <Field label="Final quality check" name="quality" required maxLength={500}/>
      </div>
      <h3>{t("Ingredients and packaging stock per batch")}</h3>
      {lines.map(({id, material}) => {
        const unit = choices.materials.find(row => row.id === Number(material))?.stock_unit;
        return <div className="form-grid" key={id}>
          <label className="field">{t("Ingredient or material")}<select name={`material-${id}`} required value={material} onChange={event => setLines(previous => previous.map(line => line.id === id ? {...line, material: event.target.value} : line))}>
            <option value="" disabled>{t("Choose an item")}</option>{choices.materials.map(item => <option key={item.id} value={item.id}>{item.name} · {item.stock_unit}</option>)}</select></label>
          <Field label={t("Quantity per batch") + (unit ? ` (${unit})` : "")} name={`quantity-${id}`} required type="number" min="0.0001" step="0.0001"/>
          <Field label={t("Cost per stock unit (₹)") + (unit ? ` / ${unit}` : "")} name={`cost-${id}`} required type="number" min="0" step="0.0001"/>
          {lines.length > 1 && <Button className="button--outline" onClick={() => setLines(previous => previous.filter(line => line.id !== id))}>Remove</Button>}
        </div>;
      })}
      <div className="actions"><Button className="button--outline" disabled={lines.length >= 80} onClick={() => {
        setLines(previous => [...previous, {id: nextLine, material: ""}]); setNextLine(nextLine + 1);
      }}>Add ingredient or material</Button></div>
      <div className="form-grid">
        <Field label="Other packaging cost per unit (₹)" name="packaging" required type="number" min="0" step="0.01" defaultValue="0"/>
        <Field label="Overhead per unit (₹)" name="variable" required type="number" min="0" step="0.01" defaultValue="0"/>
        <Field label="Fixed overhead per order (₹)" name="fixed" required type="number" min="0" step="0.01" defaultValue="0"/>
        <Field label="Delivery cost per order (₹)" name="delivery" required type="number" min="0" step="0.01" defaultValue="0"/>
        <Field label="Selling fee (%)" name="fee" required type="number" min="0" max="99.99" step="0.01" defaultValue="0"/>
        <Field label="Target markup (%)" name="markup" required type="number" min="0" max="100" step="0.01" defaultValue="0"/>
      </div>
      <label><input type="checkbox" required/> {t("I checked the recipe, yields, costs and production time.")}</label>
    </WorkflowForm>}
  </>;
}

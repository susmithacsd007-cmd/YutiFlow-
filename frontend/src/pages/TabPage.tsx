import { Card, State } from "../components/ui";

export default function TabPage({ title }: { title: string }) {
  return <>
    <div className="page-title"><h1>{title}</h1></div>
    <Card><State kind="empty">This tab is ready for its workflow.</State></Card>
  </>;
}

import { useEffect, useState } from "react";
import { request } from "../api/client";
import { LanguagePicker, useLanguage } from "../components/Language";
import { Button, Card, PageHeading, State } from "../components/ui";
import type { Coordinator } from "../types/auth";

const periods = { today: "Today", upcoming: "Upcoming", obligations: "Open obligations", history: "History" } as const;
type Period = keyof typeof periods;
type Task = {
  id: number;
  status: string;
  stage: string;
  instructions: string[];
  assigned_quantity: string;
  unit: string;
  task_deadline: string;
  pay_basis: string;
  pay_rate: string | null;
  fixed_amount: string | null;
  expected_earnings: string;
  currency: string;
  response: "accept" | "reject" | null;
};
type Participation = { state: string; confirmed_minutes: number | null; blocks_new_work: boolean };

export default function MemberWork({ member, signOut }: { member: Coordinator; signOut: () => Promise<void> }) {
  const { t } = useLanguage();
  const [period, setPeriod] = useState<Period>("today");
  const [tasks, setTasks] = useState<Task[]>();
  const [participation, setParticipation] = useState<Participation>();
  const [error, setError] = useState("");
  const [pending, setPending] = useState<number>();
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    let active = true;
    setTasks(undefined);
    setError("");
    Promise.all([request<Task[]>(`/me/work?period=${period}`), request<Participation[]>("/me/participation")])
      .then(([work, daily]) => {
        if (active) {
          setTasks(work);
          setParticipation(daily[0]);
        }
      })
      .catch((failure: Error) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, [period, refresh]);

  async function respond(task: Task, decision: "accept" | "reject") {
    setPending(task.id);
    setError("");
    try {
      await request(`/me/work/${task.id}/response`, { decision });
      setTasks((current) => current?.map((entry) => entry.id === task.id ? { ...entry, response: decision } : entry));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : t("Could not record response"));
    } finally {
      setPending(undefined);
    }
  }

  return <main className="main">
    <div className="spread"><span>{member.name} · {member.group}</span><LanguagePicker /><Button onClick={() => void signOut()}>Sign out</Button></div>
    <PageHeading title="My work" />
    {participation && <p>{t("Daily participation")}: {t(participation.state)}{participation.confirmed_minutes !== null && ` · ${participation.confirmed_minutes} ${t("minutes")}`}</p>}
    {participation?.blocks_new_work && <p>{t("New work is blocked. Your existing obligations are still visible.")}</p>}
    <nav aria-label={t("Work periods")} className="spread">
      {(Object.keys(periods) as Period[]).map((key) => <Button key={key} aria-pressed={key === period}
        onClick={() => setPeriod(key)}>{periods[key]}</Button>)}
    </nav>
    {error && <><State kind="error">{error}</State><Button onClick={() => setRefresh((value) => value + 1)}>Retry</Button></>}
    {!tasks && !error && <State kind="loading">Loading assigned work…</State>}
    {tasks?.length === 0 && <State kind="empty">No assigned work in this period.</State>}
    {tasks?.map((task) => <Card key={task.id}>
      <h2>{task.stage}</h2>
      <p>{task.assigned_quantity} {task.unit} · {t("Due")} {new Date(task.task_deadline).toLocaleString()}</p>
      <p>{t("Agreed compensation")}: {task.pay_rate ?? task.fixed_amount} {task.currency} ({t(task.pay_basis)})</p>
      <p>{t("Expected earnings")}: {task.expected_earnings} {task.currency}</p>
      {task.instructions.length > 0 && <ul>{task.instructions.map((instruction, index) => <li key={index}>{instruction}</li>)}</ul>}
      {task.response && <p>{t(task.response === "accept" ? "Acceptance recorded" : "Rejection recorded")}</p>}
      {task.status === "planned" && !task.response && <div className="spread">
        <Button disabled={pending !== undefined} onClick={() => void respond(task, "accept")}>Accept task</Button>
        <Button disabled={pending !== undefined} onClick={() => void respond(task, "reject")}>Reject task</Button>
      </div>}
    </Card>)}
  </main>;
}

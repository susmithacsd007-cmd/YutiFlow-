import type { AssistantAnswer } from "../api/assistant";
import { useLanguage } from "./Language";

export default function AssistantExplanation({answer}: {answer: AssistantAnswer}) {
  const {t} = useLanguage();
  return <div className="assistant-explanation" aria-live="polite">
    {answer.explanation ? <>
      <h3>{t("Yukti AI explanation")}</h3>
      <p>{answer.explanation.summary}</p>
      {answer.explanation.review_points.length > 0 && <ul>
        {answer.explanation.review_points.map((point, index) => <li key={index}>{point}</li>)}
      </ul>}
    </> : <p role="status">{t("Yukti AI is unavailable right now. You can use the verified records on this page.")}</p>}
  </div>;
}

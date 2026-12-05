import { dateLabel } from "../api/dates";
import type { Dashboard } from "../types/orders";
import { translate, type Language } from "./resources";

export function formatAlert(language: Language, fallback: string, message?: Dashboard["alerts"][number]["message"]) {
  if (message?.code === "fabric_delivery_window") {
    return translate(language, "Fabric is expected on {arrival}, close to the {deadline} delivery deadline. {count} units still need acceptance.", {
      arrival: dateLabel(message.arrival, language + "-IN"),
      deadline: dateLabel(message.deadline, language + "-IN"),
      count: message.remaining,
    });
  }
  if (message?.code === "confirm_production_count") {
    return translate(language, "Please confirm today’s production count before planning dispatch.");
  }
  return fallback;
}

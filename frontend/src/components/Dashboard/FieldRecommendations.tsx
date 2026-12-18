import React from "react";
import { Clock, ListChecks } from "lucide-react";
import "./FieldRecommendations.css";

export interface RecommendationStep {
  step: number;
  id: string;
  title: string;
  detail: string;
  why: string;
  priority: "high" | "medium" | "low";
  category: "water" | "crop" | "protection" | "soil" | "data";
  timing: string;
}

interface FieldRecommendationsProps {
  steps: RecommendationStep[];
  crop?: string;
  growthStage?: string;
  stressLevel?: string;
}

const PRIORITY_LABEL: Record<RecommendationStep["priority"], string> = {
  high: "Do first",
  medium: "Soon",
  low: "When possible",
};

/** Final card of the analysis flow: 3-4 recommended next steps for the field. */
const FieldRecommendations: React.FC<FieldRecommendationsProps> = ({ steps, crop, growthStage, stressLevel }) => {
  if (!steps.length) return null;
  const situation = [crop, growthStage, stressLevel].filter(Boolean) as string[];

  return (
    <section className="field-recs" aria-labelledby="field-recs-title">
      <header className="field-recs-header">
        <h3 id="field-recs-title">
          <ListChecks size={18} aria-hidden="true" />
          Recommended next steps
        </h3>
        {situation.length > 0 && (
          <ul className="field-recs-context" aria-label="Based on">
            {situation.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        )}
      </header>

      <ol className="field-recs-list">
        {steps.map((item) => (
          <li key={item.id}>
            <article className={`rec-card rec-card-${item.priority}`}>
              <header>
                <span className="rec-num" aria-hidden="true">{item.step}</span>
                <h4>{item.title}</h4>
                <span className="rec-priority">{PRIORITY_LABEL[item.priority]}</span>
              </header>
              <p>{item.detail}</p>
              <footer>
                <span className="rec-timing">
                  <Clock size={12} aria-hidden="true" />
                  {item.timing}
                </span>
                <span className="rec-why">{item.why}</span>
              </footer>
            </article>
          </li>
        ))}
      </ol>
    </section>
  );
};

export default FieldRecommendations;

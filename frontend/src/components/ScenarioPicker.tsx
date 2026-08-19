export type Scenario = "product" | "vehicle";

interface Props {
  value: Scenario;
  disabled?: boolean;
  onChange: (scenario: Scenario) => void;
}

/**
 * Senaryo seçimi. Orchestrator ileride niyeti kendisi tespit edecek; prototipte
 * kullanıcı hangi akışta olduğunu açıkça seçiyor.
 */
export function ScenarioPicker({ value, disabled, onChange }: Props) {
  return (
    <div className="segmented" role="group" aria-label="Senaryo">
      {(["product", "vehicle"] as const).map((s) => (
        <button
          key={s}
          type="button"
          className={`segmented__item ${value === s ? "segmented__item--active" : ""}`}
          disabled={disabled}
          aria-pressed={value === s}
          onClick={() => onChange(s)}
        >
          {s === "product" ? "Ürün" : "Araç"}
        </button>
      ))}
    </div>
  );
}

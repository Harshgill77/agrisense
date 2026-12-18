import React from "react";
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer
} from "recharts";
import {
  Activity,
  Droplet
} from "lucide-react";
import { useFieldContext } from "../../layouts/DashboardLayout";
import ResultMap from "../../components/Dashboard/ResultMap";
import "../Dashboard.css";

interface MoistureDataProps {
  data: {
    field_id: string;
    stress_level: string;
    stress_score: number;
    stress_map: any;
    indicators: Record<string, number>;
    stress_time_series: Array<{
      date: string;
      stress_score: number;
      stress_class: string;
      NDMI: number;
      NDVI: number;
    }>;
    data_quality: string;
  };
  /** The crop's current growth stage from the crop step, shown next to the latest month. */
  currentStage?: string;
}

const MoistureStress: React.FC<MoistureDataProps> = ({ data, currentStage }) => {
  const { setMapOverlayMode, setMoistureGrid, selectedFieldData } = useFieldContext();
  const hasStressMap = Boolean(data?.stress_map?.features?.length);

  React.useEffect(() => {
    if (hasStressMap) {
      setMoistureGrid(data.stress_map);
      setMapOverlayMode("moisture");
    }
  }, [hasStressMap, data.stress_map, setMapOverlayMode, setMoistureGrid]);

  const getStressColor = (level: string) => {
    if (level === "No Stress") return "#3b82f6"; // Blue
    if (level === "Low Stress") return "#22c55e"; // Green
    if (level === "Moderate Stress") return "#eab308"; // Yellow
    if (level === "High Stress") return "#f97316"; // Orange
    return "#ef4444"; // Red (Severe Stress)
  };

  // Heuristic Root Zone Moisture condition representation (derived from NDMI)
  const rootZoneMoisture = Math.max(0, Math.min(100, (data.indicators?.ndmi || 0) * 120 + 40));

  const legendItems = [
    { label: "No Stress", color: "#3b82f6" },
    { label: "Low Stress", color: "#22c55e" },
    { label: "Moderate Stress", color: "#eab308" },
    { label: "High Stress", color: "#f97316" },
    { label: "Severe Stress", color: "#ef4444" }
  ];

  // Average stress per month from the real stress time series (last 120 days). This used to be a fixed
  // made-up list ("Sowing, Seedling, Tillering, Flowering (Current)") that ignored the crop and its stage.
  const stressClass = (score: number) =>
    score < 20 ? "No Stress" : score < 40 ? "Low Stress" : score < 60 ? "Moderate Stress" : score < 80 ? "High Stress" : "Severe Stress";
  const monthlyStress = React.useMemo(() => {
    const byMonth = new Map<string, number[]>();
    for (const point of data.stress_time_series || []) {
      if (!point?.date || typeof point.stress_score !== "number") continue;
      const key = point.date.slice(0, 7);
      byMonth.set(key, [...(byMonth.get(key) || []), point.stress_score]);
    }
    const months = [...byMonth.keys()].sort().slice(-4);
    return months.map((key, i) => {
      const scores = byMonth.get(key) || [];
      const avg = scores.reduce((sum, s) => sum + s, 0) / scores.length;
      const isNow = i === months.length - 1;
      const name = new Date(`${key}-01T00:00:00`).toLocaleString("en-GB", { month: "short", year: "numeric" });
      const status = isNow ? data.stress_level : stressClass(avg);
      return {
        label: isNow ? `${name} · now${currentStage ? ` (${currentStage})` : ""}` : name,
        status,
        color: getStressColor(status),
      };
    });
  }, [data.stress_time_series, data.stress_level, currentStage]);

  return (
    <div className="moisture-stress-section">
      
      {/* Title */}
      <div className="dashboard-section-header">
        <h2 className="dashboard-section-title">
          <Droplet size={36} />
          <span>Moisture stress</span>
        </h2>
        <p className="dashboard-section-subtitle">
          A 0–100 stress score combining canopy moisture, vegetation condition, radar and surface temperature.
        </p>
      </div>

      <div className="dashboard-grid-container-3col">
        
        {/* Card 1: Stress Score Dial */}
        <div className="info-card info-card-large">
          <div className="stress-header-shell">
            <span className="stress-condition-label">Current condition</span>
          </div>

          <div className="stress-dial-container">
            <div
              className="stress-dial"
              style={{
                ['--progress' as any]: Math.max(0, Math.min(100, data.stress_score)),
                ['--ring-color' as any]: getStressColor(data.stress_level),
              }}
            >
              <span className="stress-dial-value">{data.stress_score.toFixed(0)}</span>
              <span className="stress-dial-scale">/ 100</span>
            </div>

            <div className="stress-condition-text">
              <h3 className={`stress-condition-value stress-condition-value-${data.stress_level.toLowerCase().replace(' ', '-')}`} style={{ color: getStressColor(data.stress_level) }}>
                {data.stress_level}
              </h3>
              <p className="stress-dial-description">
                Weighted stress score. Above 60 means the crop is likely short of water.
              </p>
            </div>
          </div>
        </div>

        {/* Spatial moisture stress output with direct overlay */}
        <ResultMap
          geometry={selectedFieldData?.geometry}
          overlay={hasStressMap ? data.stress_map : null}
          mode="moisture"
          stressLevel={data.stress_level}
          stressScore={data.stress_score}
        />

        {/* Card 2: Stress Indicators */}
        <div className="info-card info-card-large">
          <h4 className="card-label">Indicators</h4>
          
          <div className="stress-indicators-grid">
            <div className="stress-indicator-row">
              <span className="stress-indicator-label">VCI</span>
              <strong className={`stress-indicator-value ${data.indicators?.vci > 50 ? 'stress-indicator-value-good' : 'stress-indicator-value-high'}`}>{(data.indicators?.vci || 0).toFixed(0)}%</strong>
            </div>
            
            <div className="stress-indicator-row">
              <span className="stress-indicator-label">LST</span>
              <strong className="stress-indicator-value">{data.indicators?.lst ? `${data.indicators.lst.toFixed(1)}°C` : "Not available"}</strong>
            </div>

            <div className="stress-indicator-row">
              <span className="stress-indicator-label">NDMI</span>
              <strong className={`stress-indicator-value ${data.indicators?.ndmi > 0.15 ? 'stress-indicator-value-good' : 'stress-indicator-value-warning'}`}>{(data.indicators?.ndmi || 0).toFixed(3)}</strong>
            </div>

            <div className="stress-indicator-row">
              <span className="stress-indicator-label">SAR VV</span>
              <strong className="stress-indicator-value">{(data.indicators?.sar_vv || 0).toFixed(1)} dB</strong>
            </div>

            <div className="stress-indicator-row" style={{ gridColumn: "span 2" }}>
              <span className="stress-indicator-label">SAR VH</span>
              <strong className="stress-indicator-value">{(data.indicators?.sar_vh || 0).toFixed(1)} dB</strong>
            </div>
          </div>
        </div>

        {/* Card 3: Moisture Map Legend */}
        <div className="info-card info-card-large">
          <h4 className="card-label">Map legend</h4>
          
          <div className="legend-container">
            {legendItems.map((item, i) => (
              <div key={i} className="legend-item">
                <div className="legend-color-dot" style={{ backgroundColor: item.color }} />
                <span>{item.label}</span>
              </div>
            ))}
          </div>
        </div>

      </div>

      {/* Row 2: Stress Trend & Stage Breakdown */}
      <div className="dashboard-grid-container-2col">
        
        {/* Stress Trend chart */}
        <div className="chart-container">
          <div>
            <h3 className="chart-title">Stress score over time</h3>
            <p className="chart-subtitle">Higher means drier canopy and soil</p>
          </div>
          
          <div className="chart-wrapper">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={data.stress_time_series}>
                <CartesianGrid stroke="#e3e9e2" vertical={false} />
                <XAxis dataKey="date" fontSize={11} tickLine={false} axisLine={{ stroke: "#e3e9e2" }} tick={{ fill: "#74857b" }} />
                <YAxis domain={[0, 100]} fontSize={11} tickLine={false} axisLine={false} tick={{ fill: "#74857b" }} width={32} />
                <Tooltip
                  contentStyle={{ borderRadius: 8, border: "1px solid #e3e9e2", boxShadow: "0 6px 16px -6px rgba(17,35,26,.12)", fontSize: 12 }}
                  labelStyle={{ color: "#43564b", fontWeight: 600 }}
                />
                <Line
                  type="monotone"
                  dataKey="stress_score"
                  stroke="#0e7490"
                  strokeWidth={2}
                  activeDot={{ r: 5, strokeWidth: 0 }}
                  dot={{ r: 2.5, strokeWidth: 0, fill: "#0e7490" }}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Stress by Growth Stage table */}
        <div className="info-card info-card-large">
          <h3 className="chart-title">Stress by month</h3>

          <div className="growth-stage-stress-table">
            {monthlyStress.length === 0 && (
              <div className="growth-stage-item-row">
                <span className="growth-stage-item-name">No stress history yet</span>
              </div>
            )}
            {monthlyStress.map((item) => (
              <div key={item.label} className="growth-stage-item-row">
                <span className="growth-stage-item-name">{item.label}</span>
                <span className="growth-stage-item-status" style={{ color: item.color }}>{item.status}</span>
              </div>
            ))}
          </div>
        </div>

      </div>

      {/* Moisture Summary Card */}
      <div className="moisture-summary">
        <h3 className="moisture-summary-title">Moisture summary</h3>
        
        <div className="moisture-summary-grid">
          
          <div className="moisture-summary-item">
            <span className="moisture-summary-label">Relative Root-Zone Moisture Condition</span>
            <strong className="moisture-summary-value moisture-summary-value-blue">
              {rootZoneMoisture.toFixed(0)}%
            </strong>
          </div>

          <div className="moisture-summary-item">
            <span className="moisture-summary-label">Available Water Indicator</span>
            <strong className="moisture-summary-value">
              {data.indicators?.ndwi ? ((data.indicators.ndwi + 1.0) * 10).toFixed(1) : "—"} / 20.0
            </strong>
          </div>

          <div className="moisture-summary-item">
            <span className="moisture-summary-label">Stress Trend Direction</span>
            <strong className="moisture-summary-value moisture-summary-value-stable">
              <Activity size={18} color="#3b82f6" />
              <span>Stable (Satellite proxy)</span>
            </strong>
          </div>

        </div>
      </div>

    </div>
  );
};

export default MoistureStress;

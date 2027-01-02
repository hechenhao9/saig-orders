import type { Place } from "./types";

type Line = { from: string; to: string; tone: "ask" | "yes" | "no" | "go" };

/** 校园示意图：地点、这一单要走的路，和豚豚问过的人。坐标单位是米，来自后端。 */
export function CampusMap({
  places,
  lines = [],
  marks = {},
  height = 180,
}: {
  places: Place[];
  lines?: Line[];
  marks?: Record<string, string>; // 地点 → 旁边标的字，如 “取”“送”
  height?: number;
}) {
  const at = new Map(places.map((p) => [p.name, p]));
  return (
    <svg className="map" viewBox="0 60 900 540" style={{ height }} role="img" aria-label="校园示意图">
      {lines.map((line, index) => {
        const a = at.get(line.from);
        const b = at.get(line.to);
        if (!a || !b) return null;
        // 校园里横平竖直地走：先横后竖
        return (
          <polyline
            key={index}
            className={`map-line map-${line.tone}`}
            points={`${a.x},${a.y} ${b.x},${a.y} ${b.x},${b.y}`}
          />
        );
      })}
      {places.map((place) => (
        <g key={place.name} className={place.kind ? "map-spot" : "map-dorm"}>
          <circle cx={place.x} cy={place.y} r={marks[place.name] ? 16 : 9} />
          {marks[place.name] && (
            <text className="map-mark" x={place.x} y={place.y + 6}>
              {marks[place.name]}
            </text>
          )}
          <text x={place.x} y={place.y - 20}>
            {place.name}
          </text>
        </g>
      ))}
    </svg>
  );
}

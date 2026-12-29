import React from "react";
import { Shield, Clock } from "lucide-react";

const NODE_POSITIONS = {
  order_items: { x: 250, y: 70 },
  products: { x: 480, y: 70 },
  orders: { x: 90, y: 185 },
  users: { x: 250, y: 270 },
  events: { x: 450, y: 270 },
  ga_sessions: { x: 640, y: 170 },
};

export default function JoinGraphSvg({
  entities = [],
  joins = [],
  highlightedEdges = [],
  selectedEntity = null,
  onSelectEntity,
}) {
  const highlightedSet = new Set(highlightedEdges);

  return (
    <div className="border border-rule rounded-sm drafting-grid overflow-x-auto">
      <svg
        viewBox="0 0 780 345"
        className="w-full min-w-[640px] h-[320px] select-none"
      >
        <defs>
          <marker
            id="arrow-muted"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="5"
            markerHeight="5"
            orient="auto-start-reverse"
          >
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#9E9687" />
          </marker>
          <marker
            id="arrow-active"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#0E7C5B" />
          </marker>
        </defs>

        {joins.map((j) => {
          const from = NODE_POSITIONS[j.left_entity];
          const to = NODE_POSITIONS[j.right_entity];
          if (!from || !to) return null;
          const active = highlightedSet.has(j.path);
          const midX = (from.x + to.x) / 2;
          const midY = (from.y + to.y) / 2;
          return (
            <g key={j.name}>
              <line
                x1={from.x}
                y1={from.y}
                x2={to.x}
                y2={to.y}
                stroke={active ? "#0E7C5B" : "#B8B0A0"}
                strokeWidth={active ? 2.5 : 1.5}
                strokeDasharray={active ? undefined : "4 3"}
                markerEnd={active ? "url(#arrow-active)" : "url(#arrow-muted)"}
              />
              <rect
                x={midX - 52}
                y={midY - 10}
                width="104"
                height="20"
                rx="2"
                fill={active ? "#E7F5EF" : "#FFFFFF"}
                stroke={active ? "#0E7C5B" : "#D8D3C8"}
              />
              <text
                x={midX}
                y={midY + 3.5}
                textAnchor="middle"
                className="font-mono text-[9.5px]"
                fill={active ? "#0E7C5B" : "#525866"}
              >
                {j.relationship}
              </text>
            </g>
          );
        })}

        {entities.map((e) => {
          const pos = NODE_POSITIONS[e.name];
          if (!pos) return null;
          const isSelected = selectedEntity === e.name;
          const w = 152;
          const h = 58;
          return (
            <g
              key={e.name}
              transform={`translate(${pos.x - w / 2}, ${pos.y - h / 2})`}
              onClick={() => onSelectEntity?.(e.name)}
              className="cursor-pointer"
            >
              <rect
                width={w}
                height={h}
                rx="3"
                fill={isSelected ? "#141619" : "#FFFFFF"}
                stroke={isSelected ? "#141619" : e.has_row_policy ? "#2557A7" : "#B8B0A0"}
                strokeWidth={isSelected ? 2 : 1.25}
              />
              <text
                x={12}
                y={22}
                className="font-mono text-[12px] font-semibold"
                fill={isSelected ? "#FFFFFF" : "#141619"}
              >
                {e.name}
              </text>
              <text
                x={12}
                y={40}
                className="font-mono text-[9.5px]"
                fill={isSelected ? "#C7CCD6" : "#767C88"}
              >
                pk: {e.primary_key}
              </text>
              {e.has_row_policy && (
                <g transform={`translate(${w - 24}, 10)`}>
                  <title>Row-Level Security Policy Applied</title>
                  <rect width="16" height="16" rx="2" fill="#EAF0FB" />
                  <Shield x="3" y="3" width="10" height="10" stroke="#2557A7" strokeWidth="2" />
                </g>
              )}
              {e.partition?.required && (
                <g transform={`translate(${w - (e.has_row_policy ? 44 : 24)}, 10)`}>
                  <title>Mandatory _TABLE_SUFFIX partition bound</title>
                  <rect width="16" height="16" rx="2" fill="#FDF4E3" />
                  <Clock x="3" y="3" width="10" height="10" stroke="#B4690E" strokeWidth="2" />
                </g>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

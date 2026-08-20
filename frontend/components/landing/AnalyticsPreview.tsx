"use client";

import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
  LineChart, Line, PieChart, Pie, Cell,
} from "recharts";
import { SectionHeading } from "./SectionHeading";

const topicData = [
  { topic: "Algebra", score: 82 },
  { topic: "Geometry", score: 68 },
  { topic: "Trig", score: 74 },
  { topic: "Stats", score: 91 },
  { topic: "Calc", score: 55 },
];

const trendData = [
  { month: "Jan", avg: 72 },
  { month: "Feb", avg: 75 },
  { month: "Mar", avg: 78 },
  { month: "Apr", avg: 81 },
  { month: "May", avg: 84 },
];

const difficultyData = [
  { name: "Easy", value: 35, color: "#22c55e" },
  { name: "Medium", value: 45, color: "#6366f1" },
  { name: "Hard", value: 20, color: "#f59e0b" },
];

export function AnalyticsPreview() {
  return (
    <section className="py-20 sm:py-28 bg-muted/30">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          badge="Analytics"
          title="Insights that drive better teaching decisions"
          subtitle="Average scores, topic analysis, difficulty breakdown, class rankings, and performance trends — interactive and instant."
          className="mb-14"
        />

        <div className="grid md:grid-cols-2 xl:grid-cols-4 gap-4 mb-4">
          {[
            { label: "Class Average", value: "78.4%", change: "+5.2%" },
            { label: "Students", value: "42", change: "Active" },
            { label: "Weak Topics", value: "3", change: "Flagged" },
            { label: "Top Performer", value: "94%", change: "Rahul K." },
          ].map((stat) => (
            <div key={stat.label} className="rounded-2xl border bg-card p-5 card-hover">
              <p className="text-xs text-muted-foreground">{stat.label}</p>
              <p className="text-2xl font-bold mt-1">{stat.value}</p>
              <p className="text-xs text-emerald-600 mt-1">{stat.change}</p>
            </div>
          ))}
        </div>

        <div className="grid lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 rounded-2xl border bg-card p-5">
            <p className="text-sm font-medium mb-4">Topic Performance</p>
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={topicData}>
                <CartesianGrid strokeDasharray="3 3" className="stroke-muted" />
                <XAxis dataKey="topic" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="score" fill="hsl(var(--primary))" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>

          <div className="rounded-2xl border bg-card p-5">
            <p className="text-sm font-medium mb-4">Difficulty Mix</p>
            <ResponsiveContainer width="100%" height={220}>
              <PieChart>
                <Pie data={difficultyData} dataKey="value" cx="50%" cy="50%" innerRadius={50} outerRadius={80}>
                  {difficultyData.map((d) => (
                    <Cell key={d.name} fill={d.color} />
                  ))}
                </Pie>
                <Tooltip />
              </PieChart>
            </ResponsiveContainer>
          </div>

          <div className="lg:col-span-3 rounded-2xl border bg-card p-5">
            <p className="text-sm font-medium mb-4">Performance Trend</p>
            <ResponsiveContainer width="100%" height={200}>
              <LineChart data={trendData}>
                <CartesianGrid strokeDasharray="3 3" className="stroke-muted" />
                <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} domain={[60, 100]} />
                <Tooltip />
                <Line type="monotone" dataKey="avg" stroke="hsl(var(--primary))" strokeWidth={2} dot={{ r: 4 }} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
    </section>
  );
}

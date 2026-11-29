"use client";
import React, { useState } from "react";
import Landing from "./Landing";
import Dashboard from "./Dashboard";

export default function Page() {
  const [launched, setLaunched] = useState(false);
  if (!launched) return <Landing onLaunch={() => setLaunched(true)} />;
  return <Dashboard />;
}
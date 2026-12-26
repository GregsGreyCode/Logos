// #/agents: the Routines tab, and one agent's own pages under it.
// 7 Dec: Routines is one page for every routine the person may see, across agents (routines-home.js); it was one
// agent's page ("What <agent> does on its own"), which the owner found the wrong way round. #/agents?agent=<name> is that
// page filtered to one agent; the old #/agents/<name> comes there (app.js). A spoken routine's builder is
// #/agents/<name>/routines/<id or new> (routines.js). Stop and Start, which sat at the top of the old page without a
// word of what they did, are in the agent's settings now (agent-settings.js).
export async function agentsView(root, [agentArg, sub, third]) {
  if (agentArg && sub === 'routines' && third) {   // 6 Dec: one routine, or a new one (routines.js)
    const { routineView } = await import('./routines.js');
    return routineView(root, agentArg, third);
  }
  if (agentArg && sub === 'settings' && third === 'rules') {   // the rules it follows (rules.js)
    const { agentRulesView } = await import('./rules.js');
    return agentRulesView(root, agentArg);
  }
  if (agentArg && sub === 'settings') {             // E6: the agent's settings page (agent-settings.js)
    const { agentSettingsView } = await import('./agent-settings.js');
    return agentSettingsView(root, agentArg);
  }
  if (agentArg && (sub === 'vault' || sub === 'files')) {   // F47 phase 3: what people sent it, its Vault (files.js; "files" before 4 Dec)
    const { filesView } = await import('./files.js');
    return filesView(root, agentArg);
  }
  if (agentArg && sub === 'activity') {             // S6.6: its recent runs (activity.js)
    const { activityView } = await import('./activity.js');
    return activityView(root, agentArg);
  }
  const { routinesHome } = await import('./routines-home.js');
  return routinesHome(root);
}

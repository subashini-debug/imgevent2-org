(() => {
  const initialNode = document.getElementById("initialStateJson");
  let appState = initialNode ? JSON.parse(initialNode.textContent) : {
    event_title: "Live Event Leaderboard",
    team_count: 0,
    teams: [],
    leaderboard: [],
    updated_at: ""
  };

  const page = document.body.dataset.page || "register";
  const dirtyScores = new Map();

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function showFeedback(elementId, message, type = "success") {
    const el = document.getElementById(elementId);
    if (!el) return;
    el.textContent = message;
    el.className = `feedback ${type}`;
  }

  function organizerHeaders(extra = {}) {
    const headers = { ...extra };
    const pinInput = document.getElementById("organizerPinInput");
    if (pinInput && pinInput.value.trim()) {
      headers["X-Organizer-Pin"] = pinInput.value.trim();
    }
    return headers;
  }

  async function apiRequest(url, options = {}) {
    const response = await fetch(url, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.detail || `Request failed (${response.status})`);
    }
    return data;
  }

  function updateSharedHeader(state) {
    const titleEl = document.getElementById("eventTitleHeading");
    if (titleEl) titleEl.textContent = state.event_title;

    const metaEl = document.getElementById("teamCountMeta");
    if (metaEl) {
      const count = state.team_count ?? 0;
      metaEl.textContent = `${count} ${count === 1 ? "team" : "teams"} registered`;
    }
  }

  function renderRegisterPage(state) {
    const countBadge = document.getElementById("rosterCountBadge");
    if (countBadge) countBadge.textContent = state.team_count ?? 0;

    const listEl = document.getElementById("registeredTeamsList");
    if (!listEl) return;

    if (!state.teams || state.teams.length === 0) {
      listEl.innerHTML = `<div class="empty-state">No teams registered yet. Be the first to enter your team name!</div>`;
      return;
    }

    listEl.innerHTML = state.teams
      .map((team) => `
        <div class="roster-item">
          <div>
            <div class="roster-name">${escapeHtml(team.name)}</div>
            ${team.members ? `<div class="roster-members">${escapeHtml(team.members)}</div>` : ""}
          </div>
          <div class="roster-score">${escapeHtml(team.score)} pts</div>
        </div>
      `)
      .join("");
  }

  function renderOrganizerPage(state) {
    const titleInput = document.getElementById("eventTitleInput");
    if (titleInput && document.activeElement !== titleInput) {
      titleInput.value = state.event_title;
    }

    const container = document.getElementById("organizerTeamsContainer");
    if (!container) return;

    const searchInput = document.getElementById("teamSearchInput");
    const query = searchInput ? searchInput.value.trim().toLowerCase() : "";
    const filtered = (state.teams || []).filter((team) =>
      team.name.toLowerCase().includes(query) ||
      (team.members || "").toLowerCase().includes(query)
    );

    if (filtered.length === 0) {
      container.innerHTML = `<div class="empty-state">${
        state.teams.length === 0
          ? "No teams registered yet. Participants can enter their team names on the Enter Team page, or you can quick-add one above."
          : "No teams match your filter."
      }</div>`;
      return;
    }

    const rowsHtml = filtered
      .map((team) => {
        const draft = dirtyScores.get(team.id);
        const currentScore = draft?.score ?? team.score;
        const currentNote = draft?.note ?? (team.note || "");
        return `
          <tr data-team-id="${team.id}">
            <td>
              <strong>${escapeHtml(team.name)}</strong>
              ${team.members ? `<div class="muted small">${escapeHtml(team.members)}</div>` : ""}
            </td>
            <td>
              <input
                type="number"
                step="any"
                class="score-input"
                data-role="score-input"
                data-team-id="${team.id}"
                value="${escapeHtml(currentScore)}"
                aria-label="Score for ${escapeHtml(team.name)}"
              >
            </td>
            <td>
              <div class="quick-steps">
                <button type="button" class="btn btn-secondary btn-sm" data-delta="-1" data-team-id="${team.id}">-1</button>
                <button type="button" class="btn btn-secondary btn-sm" data-delta="1" data-team-id="${team.id}">+1</button>
                <button type="button" class="btn btn-secondary btn-sm" data-delta="5" data-team-id="${team.id}">+5</button>
                <button type="button" class="btn btn-secondary btn-sm" data-delta="10" data-team-id="${team.id}">+10</button>
              </div>
            </td>
            <td>
              <input
                type="text"
                maxlength="200"
                class="note-input"
                data-role="note-input"
                data-team-id="${team.id}"
                value="${escapeHtml(currentNote)}"
                placeholder="Optional note"
                aria-label="Scoring note for ${escapeHtml(team.name)}"
              >
            </td>
            <td>
              <div class="row-actions">
                <button type="button" class="btn btn-primary btn-sm" data-action="save-row" data-team-id="${team.id}">Save</button>
                <button type="button" class="btn btn-danger btn-sm" data-action="delete-row" data-team-id="${team.id}">Delete</button>
              </div>
            </td>
          </tr>
        `;
      })
      .join("");

    container.innerHTML = `
      <table>
        <thead>
          <tr>
            <th>Team</th>
            <th>Score</th>
            <th>Quick Adjust</th>
            <th>Note</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>${rowsHtml}</tbody>
      </table>
    `;
  }

  function renderLeaderboardPage(state) {
    const titleEl = document.getElementById("leaderboardEventTitle");
    if (titleEl) titleEl.textContent = state.event_title;

    const countEl = document.getElementById("statTeamCount");
    if (countEl) countEl.textContent = state.team_count ?? 0;

    const topScoreEl = document.getElementById("statTopScore");
    const leaderboard = state.leaderboard || [];
    if (topScoreEl) {
      topScoreEl.textContent = leaderboard.length > 0 ? leaderboard[0].score : 0;
    }

    const updatedEl = document.getElementById("lastUpdatedLabel");
    if (updatedEl && state.updated_at) {
      const dt = new Date(state.updated_at);
      updatedEl.textContent = Number.isNaN(dt.getTime())
        ? `Updated ${state.updated_at}`
        : `Last updated ${dt.toLocaleTimeString()}`;
    }

    const podiumEl = document.getElementById("podiumGrid");
    if (podiumEl) {
      const topThree = leaderboard.slice(0, 3);
      if (topThree.length === 0) {
        podiumEl.innerHTML = "";
      } else {
        podiumEl.innerHTML = topThree
          .map((team, idx) => `
            <article class="podium-card podium-${idx + 1}">
              <div class="row-between">
                <span class="rank-pill rank-${team.rank <= 3 ? team.rank : 3}">#${team.rank}</span>
                <span class="muted small">${team.rank === 1 ? "Leader" : `Rank ${team.rank}`}</span>
              </div>
              <h3>${escapeHtml(team.name)}</h3>
              ${team.members ? `<p class="muted small">${escapeHtml(team.members)}</p>` : ""}
              ${team.note ? `<p class="muted small">${escapeHtml(team.note)}</p>` : ""}
              <div class="podium-score">${escapeHtml(team.score)} <span class="muted small">pts</span></div>
            </article>
          `)
          .join("");
      }
    }

    const tableContainer = document.getElementById("leaderboardTableContainer");
    if (!tableContainer) return;

    if (leaderboard.length === 0) {
      tableContainer.innerHTML = `<div class="empty-state">No teams on the leaderboard yet. Teams can register on the Enter Team page!</div>`;
      return;
    }

    const rowsHtml = leaderboard
      .map((team) => {
        const badgeClass = team.rank <= 3 ? `rank-${team.rank}` : "";
        return `
          <tr>
            <td><span class="rank-pill ${badgeClass}">#${team.rank}</span></td>
            <td>
              <strong>${escapeHtml(team.name)}</strong>
              ${team.members ? `<div class="muted small">${escapeHtml(team.members)}</div>` : ""}
            </td>
            <td class="muted small">${escapeHtml(team.note || "—")}</td>
            <td class="score-cell">${escapeHtml(team.score)}</td>
          </tr>
        `;
      })
      .join("");

    tableContainer.innerHTML = `
      <table>
        <thead>
          <tr>
            <th>Rank</th>
            <th>Team</th>
            <th>Notes</th>
            <th>Score</th>
          </tr>
        </thead>
        <tbody>${rowsHtml}</tbody>
      </table>
    `;
  }

  function stateSignature(state) {
    return JSON.stringify({
      event_title: state.event_title,
      teams: state.teams,
    });
  }

  let lastSignature = stateSignature(appState);

  function renderAll(state, force = false) {
    const nextSignature = stateSignature(state);
    appState = state;
    updateSharedHeader(state);
    if (!force && nextSignature === lastSignature) {
      return;
    }
    lastSignature = nextSignature;
    if (page === "register") renderRegisterPage(state);
    if (page === "organizer") renderOrganizerPage(state);
    if (page === "leaderboard") renderLeaderboardPage(state);
  }

  let refreshInFlight = false;

  async function refreshState() {
    if (refreshInFlight) return;
    refreshInFlight = true;
    try {
      const fresh = await apiRequest("/api/state");
      renderAll(fresh);
    } catch {
      // Keep current UI if transient refresh fails.
    } finally {
      refreshInFlight = false;
    }
  }

  function bindRegisterHandlers() {
    const form = document.getElementById("registerTeamForm");
    if (!form) return;

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const nameInput = document.getElementById("teamNameInput");
      const membersInput = document.getElementById("teamMembersInput");
      const submitBtn = document.getElementById("registerSubmitBtn");

      const name = nameInput.value.trim();
      const members = membersInput.value.trim();
      if (!name) {
        showFeedback("registerFeedback", "Please enter a team name.", "error");
        return;
      }

      submitBtn.disabled = true;
      try {
        const res = await apiRequest("/api/teams", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name, members }),
        });
        nameInput.value = "";
        membersInput.value = "";
        renderAll(res.state);
        showFeedback(
          "registerFeedback",
          `Team "${res.team.name}" is registered! The organizer can now assign scores.`,
          "success"
        );
      } catch (err) {
        showFeedback("registerFeedback", err.message, "error");
      } finally {
        submitBtn.disabled = false;
      }
    });
  }

  function bindOrganizerHandlers() {
    const titleForm = document.getElementById("eventTitleForm");
    if (titleForm) {
      titleForm.addEventListener("submit", async (event) => {
        event.preventDefault();
        const titleInput = document.getElementById("eventTitleInput");
        try {
          const res = await apiRequest("/api/settings", {
            method: "PATCH",
            headers: organizerHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({ event_title: titleInput.value }),
          });
          renderAll(res.state);
          showFeedback("organizerFeedback", `Event title updated to "${res.event_title}".`, "success");
        } catch (err) {
          showFeedback("organizerFeedback", err.message, "error");
        }
      });
    }

    const quickAddForm = document.getElementById("organizerAddTeamForm");
    if (quickAddForm) {
      quickAddForm.addEventListener("submit", async (event) => {
        event.preventDefault();
        const input = document.getElementById("organizerTeamNameInput");
        const name = input.value.trim();
        if (!name) return;

        try {
          const res = await apiRequest("/api/teams", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name }),
          });
          input.value = "";
          renderAll(res.state);
          showFeedback("organizerFeedback", `Added team "${res.team.name}".`, "success");
        } catch (err) {
          showFeedback("organizerFeedback", err.message, "error");
        }
      });
    }

    const searchInput = document.getElementById("teamSearchInput");
    if (searchInput) {
      searchInput.addEventListener("input", () => renderOrganizerPage(appState));
    }

    const container = document.getElementById("organizerTeamsContainer");
    if (container) {
      container.addEventListener("input", (event) => {
        const target = event.target;
        const teamId = Number(target.dataset.teamId);
        if (!teamId) return;
        const row = target.closest("tr");
        const scoreEl = row?.querySelector('[data-role="score-input"]');
        const noteEl = row?.querySelector('[data-role="note-input"]');
        dirtyScores.set(teamId, {
          score: scoreEl ? scoreEl.value : "0",
          note: noteEl ? noteEl.value : "",
        });
      });

      container.addEventListener("click", async (event) => {
        const btn = event.target.closest("button");
        if (!btn) return;
        const teamId = Number(btn.dataset.teamId);
        if (!teamId) return;

        if (btn.dataset.delta !== undefined) {
          const delta = Number(btn.dataset.delta);
          try {
            const res = await apiRequest(`/api/teams/${teamId}/score`, {
              method: "PATCH",
              headers: organizerHeaders({ "Content-Type": "application/json" }),
              body: JSON.stringify({ delta }),
            });
            dirtyScores.delete(teamId);
            renderAll(res.state);
            showFeedback(
              "organizerFeedback",
              `Updated "${res.team.name}" to ${res.team.score} pts.`,
              "success"
            );
          } catch (err) {
            showFeedback("organizerFeedback", err.message, "error");
          }
          return;
        }

        if (btn.dataset.action === "save-row") {
          const row = btn.closest("tr");
          const scoreEl = row?.querySelector('[data-role="score-input"]');
          const noteEl = row?.querySelector('[data-role="note-input"]');
          const parsedScore = Number(scoreEl?.value);
          if (Number.isNaN(parsedScore)) {
            showFeedback("organizerFeedback", "Please enter a valid number for the score.", "error");
            return;
          }

          try {
            const res = await apiRequest(`/api/teams/${teamId}/score`, {
              method: "PATCH",
              headers: organizerHeaders({ "Content-Type": "application/json" }),
              body: JSON.stringify({
                score: parsedScore,
                note: noteEl ? noteEl.value : "",
              }),
            });
            dirtyScores.delete(teamId);
            renderAll(res.state);
            showFeedback(
              "organizerFeedback",
              `Saved "${res.team.name}" (${res.team.score} pts).`,
              "success"
            );
          } catch (err) {
            showFeedback("organizerFeedback", err.message, "error");
          }
          return;
        }

        if (btn.dataset.action === "delete-row") {
          try {
            const res = await apiRequest(`/api/teams/${teamId}`, {
              method: "DELETE",
              headers: organizerHeaders(),
            });
            dirtyScores.delete(teamId);
            renderAll(res.state);
            showFeedback("organizerFeedback", "Team removed.", "success");
          } catch (err) {
            showFeedback("organizerFeedback", err.message, "error");
          }
        }
      });
    }

    const saveAllBtn = document.getElementById("saveAllScoresBtn");
    if (saveAllBtn) {
      saveAllBtn.addEventListener("click", async () => {
        const rows = document.querySelectorAll("#organizerTeamsContainer tbody tr");
        const updates = [];
        for (const row of rows) {
          const teamId = Number(row.dataset.teamId);
          const scoreEl = row.querySelector('[data-role="score-input"]');
          const noteEl = row.querySelector('[data-role="note-input"]');
          const parsedScore = Number(scoreEl?.value);
          if (Number.isNaN(parsedScore)) {
            showFeedback("organizerFeedback", "One or more score inputs are invalid numbers.", "error");
            return;
          }
          updates.push({
            team_id: teamId,
            score: parsedScore,
            note: noteEl ? noteEl.value : "",
          });
        }

        if (updates.length === 0) return;

        try {
          const res = await apiRequest("/api/scores/bulk", {
            method: "POST",
            headers: organizerHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({ updates }),
          });
          dirtyScores.clear();
          renderAll(res.state);
          showFeedback("organizerFeedback", `Saved scores for ${updates.length} teams.`, "success");
        } catch (err) {
          showFeedback("organizerFeedback", err.message, "error");
        }
      });
    }

    const resetBtn = document.getElementById("resetScoresBtn");
    if (resetBtn) {
      resetBtn.addEventListener("click", async () => {
        if (!window.confirm("Reset all team scores back to 0?")) return;
        try {
          const res = await apiRequest("/api/reset", {
            method: "POST",
            headers: organizerHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({ clear_teams: false }),
          });
          dirtyScores.clear();
          renderAll(res.state);
          showFeedback("organizerFeedback", "All team scores reset to 0.", "success");
        } catch (err) {
          showFeedback("organizerFeedback", err.message, "error");
        }
      });
    }

    const clearBtn = document.getElementById("clearTeamsBtn");
    if (clearBtn) {
      clearBtn.addEventListener("click", async () => {
        if (!window.confirm("Remove ALL registered teams and scores?")) return;
        try {
          const res = await apiRequest("/api/reset", {
            method: "POST",
            headers: organizerHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({ clear_teams: true }),
          });
          dirtyScores.clear();
          renderAll(res.state);
          showFeedback("organizerFeedback", "All teams cleared.", "success");
        } catch (err) {
          showFeedback("organizerFeedback", err.message, "error");
        }
      });
    }
  }

  function connectLiveUpdates() {
    const dot = document.getElementById("liveStatusDot");
    const text = document.getElementById("liveStatusText");

    setInterval(() => {
      if (document.visibilityState === "visible") {
        refreshState();
      }
    }, 3000);

    if (typeof EventSource === "undefined") {
      if (dot) dot.classList.add("connected");
      if (text) text.textContent = "Auto-refresh active";
      return;
    }

    const source = new EventSource("/api/events");
    source.addEventListener("connected", () => {
      if (dot) dot.classList.add("connected");
      if (text) text.textContent = "Live updates connected";
    });
    source.addEventListener("state_changed", () => {
      refreshState();
    });
    source.onerror = () => {
      if (dot) dot.classList.remove("connected");
      if (text) text.textContent = "Auto-refresh active (3s)";
    };
  }

  renderAll(appState, true);
  if (page === "register") bindRegisterHandlers();
  if (page === "organizer") bindOrganizerHandlers();
  connectLiveUpdates();
})();

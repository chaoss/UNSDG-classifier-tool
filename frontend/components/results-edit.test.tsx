import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import Results from "./results";

afterEach(() => {
  cleanup();
});

describe("Results editing at low or no relevance", () => {
  it("offers editing and adding an SDG when no predictions passed the cutoff", async () => {
    const user = userEvent.setup();
    render(
      <Results
        results={{
          projectName: "example",
          projectUrl: "https://github.com/example/project",
          predictions: [],
          recommendation: {
            reason: "no_sdg_signals",
            suggestions: ["Describe the real-world impact."],
            text_quality: 0.2,
          },
        }}
        setResults={vi.fn()}
        setError={vi.fn()}
      />,
    );

    await user.click(
      screen.getByRole("button", { name: "Maybe, we need some edits" }),
    );

    expect(
      screen.getByRole("heading", { name: "Edit SDG Predictions" }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Add New SDG/ }));

    expect(
      screen.getByRole("heading", { name: "Add New SDG Goal" }),
    ).toBeInTheDocument();
  });

  it("keeps a low-score prediction editable in the same modal", async () => {
    const user = userEvent.setup();
    render(
      <Results
        results={{
          projectName: "example",
          projectUrl: "https://github.com/example/project",
          predictions: {
            "SDG 3": { prediction: 0.05, sdg: "SDG 3: Good Health and Well-Being" },
          },
          recommendation: null,
        }}
        setResults={vi.fn()}
        setError={vi.fn()}
      />,
    );

    await user.click(
      screen.getByRole("button", { name: "Maybe, we need some edits" }),
    );

    expect(screen.getByDisplayValue("0.05")).toBeEnabled();
  });
});

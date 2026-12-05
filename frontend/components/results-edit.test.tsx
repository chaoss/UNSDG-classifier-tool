import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import Results from "./results";

afterEach(() => {
  cleanup();
});

describe("Results editing at low or no relevance", () => {
  it("adds and saves an SDG when no predictions passed the cutoff", async () => {
    const user = userEvent.setup();
    const setResults = vi.fn();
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
        setResults={setResults}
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

    await user.click(
      screen.getByRole("button", { name: /Select an SDG/ }),
    );
    await user.click(screen.getByText("SDG 4 - Quality Education"));

    const newScoreInput = screen.getByDisplayValue("1");
    await user.clear(newScoreInput);
    await user.type(newScoreInput, "0.25");

    await user.click(screen.getByRole("button", { name: "Add SDG" }));

    expect(screen.getByDisplayValue("0.25")).toBeEnabled();

    await user.click(screen.getByRole("button", { name: "Save Changes" }));

    expect(setResults).toHaveBeenCalledTimes(1);
    expect(setResults).toHaveBeenCalledWith(
      expect.objectContaining({
        projectName: "example",
        predictions: {
          "0": {
            prediction: 0.25,
            sdg: {
              "@type": "sdg",
              code: "4",
              icon: "https://aurora-sdg-classifier.uni-due.de/resources/sdg_icon_4.png",
              id: "http://metadata.un.org/sdg/4",
              name: "Quality Education",
              label: "Goal 4",
              type: "Goal",
            },
          },
        },
      }),
    );
  });

  it("changes and saves a low-score prediction through the same modal", async () => {
    const user = userEvent.setup();
    const setResults = vi.fn();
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
        setResults={setResults}
        setError={vi.fn()}
      />,
    );

    await user.click(
      screen.getByRole("button", { name: "Maybe, we need some edits" }),
    );

    const scoreInput = screen.getByDisplayValue("0.05");
    expect(scoreInput).toBeEnabled();

    await user.clear(scoreInput);
    await user.type(scoreInput, "0.42");

    await user.click(screen.getByRole("button", { name: "Save Changes" }));

    expect(setResults).toHaveBeenCalledTimes(1);
    expect(setResults).toHaveBeenCalledWith(
      expect.objectContaining({
        predictions: {
          "SDG 3": {
            prediction: 0.42,
            sdg: "SDG 3: Good Health and Well-Being",
          },
        },
      }),
    );
  });
});

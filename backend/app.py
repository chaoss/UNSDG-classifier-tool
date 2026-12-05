import os
import requests
from flask import Flask, jsonify, request
from flask_cors import CORS
from embedding_url import classify_fetched_repo, fetch_repo_text
from aurora_api import main as aurora_classify
from dotenv import load_dotenv
from services.recommendation_pipeline import assess_relevance
from services.repo_fetcher import get_provider

load_dotenv()

try:
    from services.repo_fetcher import (
        InvalidURLError,
        UnsupportedHostError,
        RepositoryNotFoundError,
        RateLimitError,
        FetchError,
    )
except Exception:
    # If import fails, degrade gracefully — all map to ValueError
    InvalidURLError         = ValueError
    UnsupportedHostError    = ValueError
    RepositoryNotFoundError = ValueError
    RateLimitError          = ValueError
    FetchError              = ValueError

app = Flask(__name__)
CORS(app)

# Aurora returns unfiltered scores, so its route applies this output cutoff.
# The ST URL classifier applies its own calibrated >= 0.3 cutoff before it
# returns from embedding_url.py and must not be filtered a second time here.
AURORA_PREDICTION_CUTOFF = 0.4


def _recommendation_payload(recommendation):
    payload = {
        "reason": recommendation["reason"],
        "suggestions": recommendation["suggestions"],
        "text_quality": recommendation["text_quality"],
    }
    for key in ("nearest_sdg", "nearest_similarity"):
        if key in recommendation:
            payload[key] = recommendation[key]
    return payload


def _filter_aurora_predictions(predictions):
    return [
        prediction
        for prediction in predictions
        if prediction.get("prediction", 0) > AURORA_PREDICTION_CUTOFF
    ]


@app.route('/api/hello', methods=['GET'])
def hello():
    return jsonify({'message': 'Hello, World!'})

@app.route('/api/validate-url', methods=['POST'])
def validate_url():
    data = request.json or {}
    projectUrl = data.get('projectUrl')

    if not projectUrl:
        return jsonify({
            'error': 'Project URL is required'
        }), 400

    try:
        # This performs:
        # 1. URL validation
        # 2. Host validation
        # 3. Repository existence/access check
        provider = get_provider(projectUrl)

        return jsonify({
            'valid': True,
            'projectUrl': provider.url,
            'message': 'Valid repository URL.'
        }), 200

    except InvalidURLError as e:
        return jsonify({
            'valid': False,
            'error': str(e),
            'message': 'Invalid repository URL.'
        }), 400

    except UnsupportedHostError as e:
        return jsonify({
            'valid': False,
            'error': str(e),
            'message': 'Repository host is not supported.'
        }), 400

    except RepositoryNotFoundError as e:
        return jsonify({
            'valid': False,
            'error': str(e),
            'message': 'Invalid repository URL. The repository does not exist or is not accessible.'
        }), 400

    except RateLimitError as e:
        return jsonify({
            'valid': False,
            'error': str(e),
            'message': 'Repository API rate limit reached. Please try again later.'
        }), 429

    except FetchError as e:
        return jsonify({
            'valid': False,
            'error': str(e),
            'message': 'Unable to verify the repository. Please try again later.'
        }), 502

    except Exception as e:
        print(f"URL validation unexpected error: {e}", flush=True)
        return jsonify({
            'valid': False,
            'error': str(e),
            'message': 'Failed to validate repository URL.'
        }), 500
# ---------------------------------------------------------------------------
# Aurora
# ---------------------------------------------------------------------------

@app.route('/api/classify_aurora', methods=['POST'])
def classify_aurora():
    data               = request.json
    projectName        = data.get('projectName')
    projectUrl         = data.get('projectUrl')
    projectDescription = data.get('projectDescription')

    if not projectDescription:
        return jsonify({'error': 'Project description is required'}), 400

    print("\n===== RUNNING AURORA API MODEL =====")
    try:
        aurora_result = aurora_classify(
            text         = projectDescription,
            project_name = projectName,
            project_url  = projectUrl,
        )
        print("Aurora API model completed successfully")
    except Exception as e:
        print(f"Aurora API model failed: {e}")
        return jsonify({"error": str(e), "message": "Aurora API classification failed"}), 500

    # ── Recommendation pipeline: assess why no SDGs were returned ──────────
    rec = assess_relevance(
        projectDescription or "",
        aurora_result.get("project_description", "") or "",
    )

    sdg_preds = aurora_result.get("sdg_predictions", {})
    preds = (
        [{"sdg": name, "prediction": score} for name, score in sdg_preds.items()]
        if isinstance(sdg_preds, dict)
        else sdg_preds
    )
    filtered = _filter_aurora_predictions(preds)

    response = {
        "projectName": aurora_result.get("project_name"),
        "projectUrl":  aurora_result.get("project_url"),
        "predictions": filtered,
        "recommendation": _recommendation_payload(rec) if not filtered else None,
    }

    return jsonify(response), 200


# ---------------------------------------------------------------------------
# ST URL
# ---------------------------------------------------------------------------

@app.route('/api/classify_st_url', methods=['POST'])
def classify_st_url():
    data               = request.json
    projectName        = data.get('projectName')
    projectUrl         = data.get('projectUrl')
    projectDescription = data.get('projectDescription', '')

    if not projectDescription:
        return jsonify({'error': 'Project description is required'}), 400

    print("\n===== RUNNING SENTENCE TRANSFORMER URL MODEL =====")

    if not projectUrl:
        return jsonify({
            "projectName": projectName,
            "projectUrl":  projectUrl,
            "predictions": [],
            "message":     "No project URL provided, skipping URL-based classification",
        }), 200

    try:
        repo_text = fetch_repo_text(
            projectUrl,
            project_description=projectDescription,
        )

        # Assess both available text sources. Relevance assessment is
        # diagnostic on both classification routes: it explains an empty
        # result and never decides whether the classifier runs, so every
        # relevance level goes through the same verification path (the
        # classifier and its own cutoff). The only skip is when there is
        # no usable classifier text: an empty summary, or the summariser
        # sentinel NO_SDG_SIGNAL, which is a typed "no signal" result
        # rather than project content to classify.
        rec = assess_relevance(
            projectDescription or "",
            repo_text.get("text")
            or repo_text.get("meta", {}).get("description", "")
            or "",
        )
        readme_assessment = assess_relevance(
            repo_text.get("readme_excerpt", "") or "",
            "",
        )
        classifier_text = (repo_text.get("text") or "").strip()
        predictions = (
            classify_fetched_repo(repo_text)["predictions"]
            if classifier_text and classifier_text != "NO_SDG_SIGNAL"
            else []
        )

    # ── 400 — bad input from the user ────────────────────────────────────────
    # These all mean the URL is wrong in some way the user can fix themselves.
    except (InvalidURLError, UnsupportedHostError, ValueError) as e:
        print(f"ST URL model bad URL: {e}")
        return jsonify({
            "error":   str(e),
            "message": "Invalid or unsupported repository URL. "
                       "Accepted: github.com, gitlab.com, codeberg.org, bitbucket.org "
                       "and self-hosted GitLab instances.",
        }), 400

    # ── 404 — repo exists in a valid URL shape but can't be reached ──────────
    except RepositoryNotFoundError as e:
        print(f"ST URL model repo not found: {e}")
        return jsonify({
            "error":   str(e),
            "message": "Repository not found. Check the URL and ensure the repo is public.",
        }), 404

    # ── 429 — rate limited by the forge API ───────────────────────────────────
    except RateLimitError as e:
        print(f"ST URL model rate limited: {e}")
        return jsonify({
            "error":   str(e),
            "message": "Rate limit hit on the repository API. Try again in a few minutes.",
        }), 429

    # ── 502 — network/HTTP failure fetching from the forge ────────────────────
    except (FetchError, requests.exceptions.HTTPError) as e:
        print(f"ST URL model fetch error: {e}")
        return jsonify({
            "error":   str(e),
            "message": "Failed to fetch repository data. "
                       "Ensure the repository is public and the URL is correct.",
        }), 502

    # ── 500 — anything else (model load failure, inference error, etc.) ───────
    except Exception as e:
        print(f"ST URL model unexpected error: {e}")
        return jsonify({
            "error":   str(e),
            "message": "Sentence Transformer URL model classification failed.",
        }), 500

    if classifier_text and classifier_text != "NO_SDG_SIGNAL":
        print("ST URL model completed successfully")
    else:
        print("Skipping ST URL classification: no usable classifier text")

    preds = [
        {"sdg": name, "prediction": score}
        for name, score in predictions
    ]
    response = {
        "projectName": projectName,
        "projectUrl":  projectUrl,
        "predictions": preds,
        "recommendation": _recommendation_payload(rec) if not preds else None,
        "readme_assessment": {
            **_recommendation_payload(readme_assessment),
            "relevant": readme_assessment["relevant"],
        },
    }
        
    return jsonify(response), 200


def _debug_enabled() -> bool:
    """Whether to run with Werkzeug's interactive debugger.

    The debugger allows arbitrary code execution on any unhandled exception, so
    this fails closed: it is off unless FLASK_DEBUG is an explicitly recognised
    truthy value. Flask's own get_debug_flag() treats *any* unrecognised string
    as true (FLASK_DEBUG=off enables it), which is the wrong way round for a
    switch that opens a remote shell.
    """
    return os.environ.get("FLASK_DEBUG", "").strip().lower() in {
        "1", "true", "yes", "on",
    }


if __name__ == '__main__':
    debug = _debug_enabled()
    if debug:
        print(
            "\n*** FLASK_DEBUG is on: the Werkzeug debugger executes arbitrary "
            "code on error.\n*** Local development only — never on a reachable "
            "host.\n"
        )

    # Default 8010 rather than Flask's 5000 — macOS AirPlay Receiver occupies 5000.
    # Override with BACKEND_PORT (.env). Whatever this binds, point
    # NEXT_PUBLIC_API_BASE_URL in frontend/.env.local at it.
    app.run(debug=debug, port=int(os.environ.get("BACKEND_PORT", 8010)))

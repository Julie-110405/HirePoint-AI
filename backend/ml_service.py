"""Local non-generative compatibility estimator."""
from pathlib import Path
from functools import lru_cache

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

MODEL = "random-forest-external-pilot-v3"
ROOT = Path(__file__).parent
FEATURES = ["skills_score", "education_score", "experience_score", "text_similarity",
            "field_score", "relevant_experience_score"]


@lru_cache(maxsize=1)
def load_model():
    model = joblib.load(ROOT / "models" / "match_model.joblib")
    if (getattr(model, "hirepoint_features_", None) != FEATURES or model.n_features_in_ != len(FEATURES)
            or getattr(model, "hirepoint_model_version_", None) != MODEL):
        raise ValueError("The model artifact does not match the screening features.")
    return model


def similarity(required, available):
    if not required or not available:
        return 0.0
    try:
        vectors = TfidfVectorizer(ngram_range=(1, 2)).fit_transform([" ".join(required), " ".join(available)])
        return float(cosine_similarity(vectors[0], vectors[1])[0, 0] * 100)
    except ValueError:
        return 0.0


def predict(skills, education, experience, text_similarity, field, relevant_experience):
    model = load_model()
    probabilities = model.predict_proba([[skills, education, experience, text_similarity, field, relevant_experience]])[0]
    return float(sum(probability * float(label) for probability, label in zip(probabilities, model.classes_)))

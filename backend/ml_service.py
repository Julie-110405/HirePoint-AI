"""Non-generative compatibility estimator; no network requests."""
from pathlib import Path
from functools import lru_cache
import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
MODEL = 'random-forest-prototype-v1'
ROOT = Path(__file__).parent
FEATURES = ['skills_score', 'education_score', 'experience_score', 'text_similarity']
@lru_cache(maxsize=1)
def load_model():
    return joblib.load(ROOT / 'models' / 'match_model.joblib')
def similarity(required, available):
    if not required or not available:
        return 0.0
    try:
        v = TfidfVectorizer(ngram_range=(1,2)).fit_transform([' '.join(required), ' '.join(available)])
        return float(cosine_similarity(v[0], v[1])[0,0] * 100)
    except ValueError:
        return 0.0
def predict(s,e,x,sim):
    model = load_model()
    probabilities = model.predict_proba([[s,e,x,sim]])[0]
    return float(sum(p * float(c) for p,c in zip(probabilities,model.classes_)))

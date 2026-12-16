

import os
from pathlib import Path
import numpy as np
import pandas as pd
from catboost import CatBoostClassifier
from sklearn.model_selection import StratifiedKFold
from sklearn.metrics import f1_score


def create_features(df):


    df = df.copy()


    df['volumetric_flow_rate'] = df['print_speed_mm_s'] * df['layer_height_mm'] * df['nozzle_diameter_mm']

    df['specific_contact_area'] = df['contact_area_cm2'] / (df['model_mass_g'] + 1e-5)

    df['temp_delta_nozzle_bed'] = df['nozzle_temp_c'] - df['bed_temp_c']

    df['mass_per_minute'] = df['model_mass_g'] / (df['estimated_time_min'] + 1e-5)

    df['is_critical_overhang'] = (df['overhang_angle_deg'] > 45).astype(int)

    df['wear_and_moisture_risk'] = df['hours_since_maintenance'] * df['filament_moisture_pct']

    return df


def main():
    print("--- Запуск продвинутого Python-пайплайна (CatBoost) ---")

    train_path = "C:/train.csv"
    test_path = "C:/test.csv"

    if not os.path.exists(train_path) or not os.path.exists(test_path):
        print("Ошибка: Проверьте, что файлы train.csv и test.csv лежат прямо в корне диска C!")
        return

    train_raw = pd.read_csv(train_path)
    test_raw = pd.read_csv(test_path)

    print(f"Исходный размер Train: {train_raw.shape}")
    print(f"Исходный размер Test:  {test_raw.shape}")

    print("\n[Feature Engineering] Генерируем физические признаки...")
    train = create_features(train_raw)
    test = create_features(test_raw)

    target_col = 'target'
    id_col = 'id'
    feature_cols = [col for col in train.columns if col not in [target_col, id_col]]

    cat_features = ['material', 'printer_model', 'bed_surface', 'filament_color']

    for col in cat_features:
        train[col] = train[col].astype(str).fillna('missing')
        test[col] = test[col].astype(str).fillna('missing')

    X = train[feature_cols]
    y = train[target_col]
    X_test = test[feature_cols]

    n_splits = 5
    skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42)

    oof_preds = np.zeros(len(train))
    test_preds = np.zeros(len(test))
    cv_scores = []

    print(f"\nЗапуск кросс-валидации на {n_splits} фолдов...")

    for fold, (train_idx, val_idx) in enumerate(skf.split(X, y)):
        X_train, y_train = X.iloc[train_idx], y.iloc[train_idx]
        X_val, y_val = X.iloc[val_idx], y.iloc[val_idx]

        model = CatBoostClassifier(
            iterations=2000,
            learning_rate=0.04,
            depth=6,
            l2_leaf_reg=3,
            eval_metric='F1',
            random_seed=42 + fold,
            verbose=400,
            early_stopping_rounds=150
        )

        model.fit(
            X_train, y_train,
            eval_set=(X_val, y_val),
            cat_features=cat_features,
            use_best_model=True
        )

        val_preds_proba = model.predict_proba(X_val)[:, 1]
        oof_preds[val_idx] = val_preds_proba

        test_preds += model.predict_proba(X_test)[:, 1] / n_splits

        val_preds_class = (val_preds_proba >= 0.5).astype(int)
        fold_f1 = f1_score(y_val, val_preds_class, average='macro')
        cv_scores.append(fold_f1)
        print(f"-> Фолд {fold + 1} завершен. Macro F1: {fold_f1:.4f}")

    print(f"\nСредний Macro F1 на кросс-валидации (порог 0.5): {np.mean(cv_scores):.4f}")

    print("\nОптимизируем решающий порог...")
    best_threshold = 0.5
    best_f1 = 0

    for threshold in np.linspace(0.3, 0.7, 81):
        score = f1_score(y, (oof_preds >= threshold).astype(int), average='macro')
        if score > best_f1:
            best_f1 = score
            best_threshold = threshold

    print(f" Лучший результат OOF Macro F1: {best_f1:.4f} при пороге {best_threshold:.2f}")

                                                                    
    final_classes = (test_preds >= best_threshold).astype(int)
    submission = pd.DataFrame({
        'id': test_raw[id_col],
        'target': final_classes
    })

    documents_dir = Path.home() / "Documents"
    submission_path = documents_dir / "submission.csv"

    submission.to_csv(submission_path, index=False)


if __name__ == "__main__":
    main()

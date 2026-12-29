import numpy as np
from sklearn.metrics import precision_score,recall_score,f1_score,matthews_corrcoef,confusion_matrix
from sklearn.calibration import calibration_curve
from direction_model import score


def evaluate(y,prob):
    pred=np.asarray(prob)>=.5
    observed,forecast=calibration_curve(y,prob,n_bins=10,strategy='uniform')
    return {**score(y,prob),'precision':float(precision_score(y,pred,zero_division=0)),
            'recall':float(recall_score(y,pred,zero_division=0)),
            'f1':float(f1_score(y,pred,zero_division=0)),
            'mcc':float(matthews_corrcoef(y,pred)),
            'confusion_matrix':confusion_matrix(y,pred,labels=[0,1]).tolist(),
            'calibration':{'mean_forecast':forecast.tolist(),'observed_frequency':observed.tolist()}}

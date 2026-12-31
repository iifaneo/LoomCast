#pragma once
#include "platform.hpp"

namespace lc::calibration {
// Same normalized residuals, damping, bounds and stopping conditions as
// fitting_service.bounded_fit. The resident presets have at most three axes.
// An unobservable or out-of-domain system is left to the full validator.
struct BoundedFit {
    using Step=std::array<double,3>;
    using Residual=vector<double>;
    int count;
    explicit BoundedFit(int n):count(n) {require(n>0 && n<=3,"Unsupported fit dimensions");}

    static double dot(const Residual &a,const Residual &b) {
        double sum=0;
        for (size_t k=0;k<a.size();++k) sum+=a[k]*b[k];
        return sum;
    }
    static double cost(const Step &x,const Residual &r) {
        return dot(r,r)+x[0]*x[0]+x[1]*x[1]+x[2]*x[2];
    }
    // One-sided Jacobi rotations measure the column singular values before
    // adding the diagonal damping. Do not conceal rank loss with damping.
    bool independent(std::array<Residual,3> cols,double minimum) const {
        if (cols[0].size()<size_t(count)) return false;
        for (int sweep=0;sweep<16;++sweep) {
            bool rotated=false;
            for (int i=0;i<count;++i) for (int j=i+1;j<count;++j) {
                auto &a=cols[i],&b=cols[j];
                double aa=dot(a,a),bb=dot(b,b),ab=dot(a,b);
                if (std::abs(ab)<=1.e-14*std::sqrt(aa*bb)) continue;
                double tau=(bb-aa)/(2.*ab);
                double t=std::copysign(1./(std::abs(tau)+std::hypot(1.,tau)),tau);
                double c=1./std::sqrt(1.+t*t),s=t*c;
                for (size_t k=0;k<a.size();++k) {
                    double x=a[k],y=b[k];
                    a[k]=c*x-s*y;
                    b[k]=s*x+c*y;
                }
                rotated=true;
            }
            if (!rotated) break;
        }
        double low=std::numeric_limits<double>::infinity(),high=1.;
        for (int i=0;i<count;++i) {
            double d=std::sqrt(dot(cols[i],cols[i]));
            if (!std::isfinite(d)) return false;
            low=std::min(low,d);
            high=std::max(high,d);
        }
        // Delegate borderline cases as well. The larger solver also supplies
        // field-specific hints for ill-conditioned observations.
        return low>std::max(minimum,1.e-6*high)*(1.+1.e-6);
    }
    Step direction(const std::array<Residual,3> &jac,const Residual &r,const Step &x,
                   double damping=1.) const {
        double rows[3][4]{};
        for (int i=0;i<count;++i) {
            for (int j=0;j<count;++j) rows[i][j]=dot(jac[i],jac[j])+(i==j?damping:0.);
            rows[i][count]=-dot(jac[i],r)-x[i];
        }
        for (int col=0;col<count;++col) {
            int pivot=col;
            for (int j=col+1;j<count;++j)
                if (std::abs(rows[j][col])>std::abs(rows[pivot][col])) pivot=j;
            if (pivot!=col) std::swap(rows[col],rows[pivot]);
            for (int j=col+1;j<count;++j) {
                double f=rows[j][col]/rows[col][col];
                for (int k=col+1;k<=count;++k) rows[j][k]-=f*rows[col][k];
            }
        }
        Step dx{};
        for (int j=count-1;j>=0;--j) {
            double b=rows[j][count];
            for (int k=j+1;k<count;++k) b-=rows[j][k]*dx[k];
            dx[j]=b/rows[j][j];
        }
        return dx;
    }
    template<class Evaluate>
    bool run(Step &x,Evaluate eval,double minimum=0.) const {
        x={};
        Residual r;
        if (!eval(x,r) || r.empty()) return false;
        for (int iter=0;iter<8;++iter) {
            std::array<Residual,3> jac;
            for (int i=0;i<count;++i) {
                double step=x[i]<=.999?.001:-.001;
                auto probe=x;
                probe[i]+=step;
                auto &col=jac[i];
                if (!eval(probe,col)) {
                    col.clear();
                    step=-step;
                    probe[i]=x[i]+step;
                    if (std::abs(probe[i])>1. || !eval(probe,col)) return false;
                }
                if (r.size()!=col.size()) return false;
                for (size_t j=0;j<r.size();++j) col[j]=(col[j]-r[j])/step;
            }
            if (!independent(jac,minimum)) return false;
            auto delta=direction(jac,r,x);
            bool accepted=false;
            for (double fraction:{1.,.5,.25,.125,.0625}) {
                Step y=x;
                double biggest=0;
                for (int i=0;i<count;++i) {
                    if (!std::isfinite(delta[i])) return false;
                    y[i]=std::max(-1.,std::min(1.,x[i]+fraction*delta[i]));
                    biggest=std::max(biggest,std::abs(y[i]-x[i]));
                }
                if (biggest<.00001) return true;
                Residual other;
                if (eval(y,other) && other.size()==r.size() && cost(y,other)<cost(x,r)) {
                    x=y;
                    r=std::move(other);
                    accepted=true;
                    break;
                }
            }
            if (!accepted) break;
        }
        return true;
    }
};
} // namespace lc::calibration

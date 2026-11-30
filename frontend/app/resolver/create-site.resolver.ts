import { Injectable } from '@angular/core';
import { Resolve, ActivatedRouteSnapshot } from '@angular/router';
import { Observable } from 'rxjs';
import { map } from 'rxjs/operators';

import { ConfigServiceG } from '../services/config-g.service';
import { ObjectService } from '../services/object.service';
import { JsonData } from '../types/jsondata';

@Injectable({ providedIn: 'root' })
export class CreateSiteResolver
  implements Resolve<{ moduleCode: string; id_sites_group: string; parents: any }>
{
  constructor(
    private _configServiceG: ConfigServiceG,
    private _objectService: ObjectService
  ) {}

  resolve(route: ActivatedRouteSnapshot): Observable<{
    moduleCode: string;
    id_sites_group: string;
    parents: any;
  }> {
    const moduleCode = route.parent.params.moduleCode ?? route.parent.parent.params.moduleCode;

    return this._objectService
      .loadParentsForCreation(route, moduleCode, this._configServiceG.config())
      .pipe(
        map((parents: JsonData) => {
          return {
            moduleCode: moduleCode,
            id_sites_group: route.queryParams.id_sites_group,
            parents: parents,
          };
        })
      );
  }
}
